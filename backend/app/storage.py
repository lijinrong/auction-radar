# backend/app/storage.py
"""SQLite 存储层：轮次快照 / 定版结果 / 参数 / 预载 / 股票静态表。"""
import json
import logging
import sqlite3
import threading
from pathlib import Path

from app.config import DEFAULT_PARAMS, params_from_dict

log = logging.getLogger("storage")

_DDL = """
CREATE TABLE IF NOT EXISTS rounds(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, ts TEXT NOT NULL,
  round_no INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS final(
  date TEXT PRIMARY KEY, ts TEXT NOT NULL, payload TEXT NOT NULL, params TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preload(date TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stocks(
  code TEXT PRIMARY KEY, name TEXT, board TEXT, prev_close REAL, prev_amount REAL, updated TEXT);
"""


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


class Store:
    """线程安全：FastAPI 线程池端点与调度器 to_thread 共用同一实例，互斥串行。"""

    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

    def init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(_DDL)

    # ── settings ────────────────────────────────────────────────
    def get_settings(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key='scoring'").fetchone()
        if row is None:
            return json.loads(_dump(DEFAULT_PARAMS))     # 深拷贝
        try:
            return params_from_dict(json.loads(row["value"]))
        except (ValueError, json.JSONDecodeError) as e:
            log.warning("settings 损坏(%s)，回退默认参数", e)
            return json.loads(_dump(DEFAULT_PARAMS))

    def set_settings(self, params: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO settings VALUES ('scoring', ?)", (_dump(params),))

    # ── final ───────────────────────────────────────────────────
    def save_final(self, date: str, ts: str, rows: list, params: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO final VALUES (?, ?, ?, ?)",
                (date, ts, _dump(rows), _dump(params)))

    def get_final(self, date: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT ts, payload, params FROM final WHERE date=?", (date,)).fetchone()
        if row is None:
            return None
        return {"ts": row["ts"], "rows": json.loads(row["payload"]),
                "params": json.loads(row["params"])}

    def final_dates(self) -> list:
        with self._lock:
            rows = self._conn.execute(
                "SELECT date FROM final ORDER BY date DESC").fetchall()
        return [r["date"] for r in rows]

    # ── rounds ──────────────────────────────────────────────────
    def save_round(self, date: str, ts: str, round_no: int, rows: list, health: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO rounds(date, ts, round_no, payload) VALUES (?, ?, ?, ?)",
                (date, ts, round_no, _dump({"rows": rows, "health": health})))

    def latest_round(self, date: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT ts, round_no, payload FROM rounds WHERE date=? "
                "ORDER BY round_no DESC LIMIT 1", (date,)).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload"])
        return {"ts": row["ts"], "round_no": row["round_no"],
                "rows": payload["rows"], "health": payload["health"]}

    # ── preload / stocks ────────────────────────────────────────
    def save_preload(self, date: str, payload: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO preload VALUES (?, ?)", (date, _dump(payload)))

    def get_preload(self, date: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM preload WHERE date=?", (date,)).fetchone()
        return json.loads(row["payload"]) if row else None

    def upsert_stocks(self, rows: list) -> None:
        from datetime import datetime, timedelta, timezone
        updated = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR REPLACE INTO stocks VALUES (?, ?, ?, ?, ?, ?)",
                [(r["code"], r.get("name"), r.get("board"), r.get("prev_close"),
                  r.get("prev_amount"), updated) for r in rows])
