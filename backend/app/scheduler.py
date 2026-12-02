# backend/app/scheduler.py
"""交易日感知的相位调度。所有时间 Asia/Shanghai。"""
import asyncio
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.collector import LiveState, build_pool, merge_rows
from app.scoring import board_stats, rank
from app.sources.eastmoney import (clist_sweep, is_trading_day, prev_trading_day,
                                   zt_pool)
from app.sources.tencent import fetch_batch
from app.sources.tdx_pkg import load_prev_day

CN = ZoneInfo("Asia/Shanghai")
log = logging.getLogger("scheduler")


def _now() -> datetime:
    return datetime.now(CN)


def phase_for(now: datetime, finalized_today: bool, preloaded: bool) -> str:
    if not is_trading_day(now.date()):
        return "off"
    t = now.strftime("%H:%M:%S")
    if t < "09:14:00":
        return "idle"
    if t < "09:20:00":
        return "preload" if not preloaded else "wait"
    if t < "09:25:30":
        return "auction"
    return "finalize" if not finalized_today else "done"


class Scheduler:
    CORE_INTERVAL = 10          # 秒：核心层轮次间隔
    SWEEP_PERIOD = 75           # 秒：发现层缓存周期（M0 理论值，待真盘校准）

    def __init__(self, store, live: LiveState, sweep_period: float | None = None):
        self.store, self.live = store, live
        self.sweep_period = sweep_period or self.SWEEP_PERIOD
        self.preloaded = False
        self.finalized_today = False
        self.round_no = 0
        self.preload: dict = {}
        self._em_fail = 0
        self._sweep: list | None = None
        self._sweep_ts = 0.0
        self._last_final_date: str | None = None

    async def run_forever(self) -> None:
        while True:
            phase = phase_for(_now(), self.finalized_today, self.preloaded)
            self._publish_phase(phase)
            try:
                if phase == "preload" or (phase == "auction" and not self.preloaded):
                    await asyncio.to_thread(self._do_preload)
                elif phase == "auction":
                    await self._auction_window()
                elif phase == "finalize":
                    await asyncio.to_thread(self._do_finalize)
            except Exception:                            # noqa: BLE001 — 相位失败不退出循环
                log.exception("phase %s failed", phase)
            await asyncio.sleep(5)

    async def _auction_window(self) -> None:
        while phase_for(_now(), self.finalized_today, self.preloaded) == "auction":
            await asyncio.to_thread(self._do_round)
            await asyncio.sleep(self.CORE_INTERVAL)

    def _publish_phase(self, phase: str) -> None:
        # 把当前相位挂到 live 快照外的旁路（api 通过 app.state 读，这里写模块级由 api 轮询）
        global CURRENT_PHASE
        CURRENT_PHASE = phase

    # ── 各相位（sync，经 to_thread 调用）──────────────────────────
    def _do_preload(self) -> None:
        prev = prev_trading_day(_now().date())
        pkg = load_prev_day(prev.isoformat())          # 昨收+昨额（盘后包）
        pool = zt_pool(prev.strftime("%Y%m%d"))        # 昨日涨停池
        self.preload = {c: {"prev_close": v["prev_close"], "prev_amount": v["prev_amount"],
                            "pool": pool.get(c)} for c, v in pkg.items()}
        self.store.save_preload(_now().date().isoformat(), self.preload)
        self.preloaded = True
        log.info("preload done: %d stocks, %d pooled (%s)", len(pkg), len(pool), prev)

    def _do_round(self) -> None:
        params = self.store.get_settings()
        codes = build_pool(self.preload, params["watchlist"])
        stale = False
        try:
            core = fetch_batch(codes)
            health = {"tencent": "ok"}
        except Exception:                               # noqa: BLE001
            core, health, stale = {}, {"tencent": "fail"}, True
        sweep = self._cached_sweep()
        if sweep is None:
            health["eastmoney"] = "degraded"
            stale = True
        else:
            health["eastmoney"] = "ok" if self._em_fail == 0 else "degraded"
        rows = merge_rows(core, sweep or [], self.preload)
        ranked = rank(rows, params)
        self.round_no += 1
        ts = _now().strftime("%H:%M:%S")
        self.live.update(self.round_no, ts, ranked, board_stats(ranked), health, stale)
        self.store.save_round(_now().date().isoformat(), ts, self.round_no, ranked, health)

    def _cached_sweep(self):
        """发现层按 sweep_period 缓存；失败累计 _em_fail（≥3 次标 degraded），保留上次结果。"""
        now = time.time()
        if self._sweep is not None and now - self._sweep_ts < self.sweep_period:
            return self._sweep
        try:
            self._sweep = clist_sweep()
            self._sweep_ts, self._em_fail = now, 0
        except Exception:                               # noqa: BLE001
            self._em_fail += 1
            log.warning("clist sweep 失败(连续 %d 次)", self._em_fail)
        return self._sweep

    def _do_finalize(self) -> None:
        snap = self.live.snapshot()
        today = _now().date().isoformat()
        self.store.save_final(today, snap["ts"], snap["rows"], self.store.get_settings())
        self.finalized_today = True
        self._last_final_date = today
        log.info("finalized: %d rows", len(snap["rows"]))


# api 层读当前相位用（避免循环导入 FastAPI app）
CURRENT_PHASE = "idle"
