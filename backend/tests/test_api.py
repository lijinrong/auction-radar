# backend/tests/test_api.py
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.collector import LiveState
from app.config import DEFAULT_PARAMS


@pytest.fixture
def client(tmp_path):
    from app.storage import Store
    s = Store(str(tmp_path / "t.db")); s.init_schema()
    live = LiveState()
    live.update(3, "09:22:10", [{"code": "600000", "score": 80.1}], {"sh_main": 1},
                {"tencent": "ok", "eastmoney": "ok"}, False)
    return TestClient(create_app(s, live)), s


def test_live(client):
    c, _ = client
    d = c.get("/api/live").json()
    assert d["round_no"] == 3 and d["rows"][0]["code"] == "600000"
    assert d["stale"] is False
    assert {"phase", "trading_day", "board_stats", "health", "ts"} <= set(d)


def test_final_404_then_roundtrip(client):
    c, s = client
    assert c.get("/api/final").status_code == 404
    s.save_final("2026-12-02", "09:25:30", [{"code": "600000"}], DEFAULT_PARAMS)
    d = c.get("/api/final?date=2026-12-02").json()
    assert d["rows"][0]["code"] == "600000" and d["params"] == DEFAULT_PARAMS
    assert c.get("/api/history/dates").json() == {"dates": ["2026-12-02"]}


def test_settings_put_validation(client):
    c, _ = client
    assert c.put("/api/settings", json={**DEFAULT_PARAMS, "min_vol_ratio": -1}).status_code == 422
    r = c.put("/api/settings", json={**DEFAULT_PARAMS, "min_amount": 5e7})
    assert r.status_code == 200 and r.json()["min_amount"] == 5e7
    assert c.get("/api/settings").json()["min_amount"] == 5e7


def test_status(client):
    c, _ = client
    d = c.get("/api/status").json()
    assert "phase" in d and "health" in d and "last_round_ts" in d

# ── 二期 T8：settle/stats 端点 ────────────────────────────────
def test_settle_and_stats(client):
    c, s = client
    assert c.get("/api/settle").status_code == 404
    s.save_settle("2026-12-03", "15:05:10",
                  {"rows": [], "summary": {"n": 0, "n_buyable": 0, "win": 0, "win_rate": None,
                                           "avg_ret": None, "limit_touch_count": 0,
                                           "unbuyable_count": 0, "skipped": []}})
    d = c.get("/api/settle?date=2026-12-03").json()
    assert d["ts"] == "15:05:10" and d["date"] == "2026-12-03"
    st = c.get("/api/stats").json()
    assert st["days"] == 1 and "dates" in st
