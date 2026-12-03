# backend/app/scheduler.py
"""交易日感知的相位调度。所有时间 Asia/Shanghai。

终审修复要点：
- C1 跨日重置（_rollover）；
- C2 主循环整体 try，任何异常只记日志不退出；相位计算走 to_thread 不阻塞事件循环；
- I1 发现层独立协程节拍（_sweep_loop），核心层 10s 轮次不被 60~80s 的全市场扫描拖慢；
- I2 sweep 缺失/超过 2 倍周期 → stale=True；
- I3 定版前重取撮合值；live 为空(重启)时先尝试恢复，恢复不了则跳过不写空定版；
- I6 预载连续失败 3 次后降级为仅自选股核心池；
- I8 竞价窗口内核心数据金额全 0 → health.auction_fields="unknown" 哨兵。
"""
import asyncio
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.collector import LiveState, build_pool, merge_rows
from app.quality import board_quality
from app.scoring import board_stats, rank
from app.settle import settle_rows
from app.sources.eastmoney import (clist_sweep, is_trading_day, market_sentiment,
                                   prev_trading_day, zt_pool_detail)
from app.sources.tdx_pkg import load_prev_day
from app.sources.ths import ths_hot, ths_limit_reason
from app.sources.tencent import fetch_batch

CN = ZoneInfo("Asia/Shanghai")
log = logging.getLogger("scheduler")


def _now() -> datetime:
    return datetime.now(CN)


def phase_for(now: datetime, finalized_today: bool, preloaded: bool,
              settled_today: bool = False) -> str:
    if not is_trading_day(now.date()):
        return "off"
    t = now.strftime("%H:%M:%S")
    if t < "09:14:00":
        return "idle"
    if t < "09:20:00":
        return "preload" if not preloaded else "wait"
    if t < "09:25:30":
        return "auction"
    if not finalized_today:
        return "finalize"          # 定版无时间窗：先定版才谈结算
    if t >= "15:05:00" and not settled_today:
        return "settle"          # 行情 15:00 已定版，晚启动服务同样可补结算
    return "done"


class Scheduler:
    CORE_INTERVAL = 10          # 秒：核心层轮次间隔
    SWEEP_PERIOD = 75           # 秒：发现层最小周期间隔（一轮实测 60~80s）
    PRELOAD_MAX_ATTEMPTS = 3    # 预载连续失败阈值，超过则降级
    SWEEP_STALE_FACTOR = 2      # sweep 年龄超过 sweep_period×2 视为陈旧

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
        self._last_core: dict = {}
        self._day: str | None = None
        self._preload_attempts = 0
        self._preload_degraded = False
        self.settled_today = False
        self.sentiment: dict | None = None
        self._ths_meta_cache: dict | None = None
        self._ths_ts = 0.0

    # ── 主循环 ─────────────────────────────────────────────────
    async def run_forever(self) -> None:
        while True:
            try:
                today = _now().date().isoformat()
                if self._day != today:
                    self._rollover(today)
                phase = await asyncio.to_thread(
                    phase_for, _now(), self.finalized_today, self.preloaded,
                    self.settled_today)
                _publish_phase(phase)
                if phase == "preload" or (phase == "auction" and not self.preloaded):
                    await asyncio.to_thread(self._do_preload)
                elif phase == "auction":
                    await self._auction_window()
                elif phase == "finalize":
                    await asyncio.to_thread(self._do_finalize)
                elif phase == "settle":
                    await asyncio.to_thread(self._do_settle)
            except Exception:                            # noqa: BLE001 — 相位失败不退出循环
                log.exception("scheduler cycle failed")
            await asyncio.sleep(5)

    def _rollover(self, today: str) -> None:
        log.info("new day %s: reset scheduler state", today)
        self._day = today
        self.preloaded = False
        self.finalized_today = False
        self.round_no = 0
        self.preload = {}
        self._sweep = None
        self._sweep_ts = 0.0
        self._em_fail = 0
        self._last_core = {}
        self._preload_attempts = 0
        self._preload_degraded = False
        self.settled_today = False
        self.sentiment = None
        self._ths_meta_cache = None
        self._ths_ts = 0.0
        # 当日已有定版（如盘中重启）→ 标记完成并把定版结果恢复进 LiveState，
        # 让 /api/live 在定版后/重启后仍能展示当天数据；新交易日则清掉昨日内存残留
        try:
            final = self.store.get_final(today)
            if final:
                self.finalized_today = True
                self.live.update(0, final["ts"], final["rows"], {}, {}, False)
            else:
                self.live.update(0, None, [], {}, {}, False)
        except Exception:                                # noqa: BLE001
            log.exception("rollover 查询定版失败")

    async def _auction_window(self) -> None:
        sweeper = asyncio.get_event_loop().create_task(self._sweep_loop())
        try:
            while True:
                phase = await asyncio.to_thread(
                    phase_for, _now(), self.finalized_today, self.preloaded)
                if phase != "auction":
                    break
                await asyncio.to_thread(self._do_round)
                await asyncio.sleep(self.CORE_INTERVAL)
        finally:
            sweeper.cancel()

    async def _sweep_loop(self) -> None:
        """发现层独立协程：串行扫描全市场，完成时刻记 _sweep_ts。"""
        while True:
            t0 = time.time()
            try:
                sweep = await asyncio.to_thread(clist_sweep)
                self._sweep = sweep
                self._sweep_ts = time.time()
                self._em_fail = 0
            except Exception:                            # noqa: BLE001
                self._em_fail += 1
                log.warning("clist sweep 失败(连续 %d 次)", self._em_fail)
            elapsed = time.time() - t0
            await asyncio.sleep(max(self.sweep_period - elapsed, 5))

    # ── 各相位（sync，经 to_thread 调用）──────────────────────
    def _do_preload(self) -> None:
        try:
            prev = prev_trading_day(_now().date())
            pkg = load_prev_day(prev.isoformat())       # 昨收+昨额（盘后包）
            detail = zt_pool_detail(prev.strftime("%Y%m%d"))   # 昨日涨停池(含封板质量字段)
            try:
                reasons = ths_limit_reason(prev.strftime("%Y%m%d"))   # 昨日题材
            except Exception:                            # noqa: BLE001
                reasons = {}
                log.warning("涨停揭秘预载失败，题材置空")
            try:
                self.sentiment = market_sentiment(prev.strftime("%Y%m%d"))
            except Exception:                            # noqa: BLE001
                self.sentiment = None
                log.warning("情绪预载失败，置空")
            if self.sentiment is None:
                log.warning("情绪为空(preload 继续)")
            self.preload = {}
            for c, v in pkg.items():
                d = detail.get(c, {})
                self.preload[c] = {
                    "prev_close": v["prev_close"], "prev_amount": v["prev_amount"],
                    "pool": d.get("pool"),
                    "board_quality": board_quality(d.get("fbt"), d.get("zbc"), d.get("fund")),
                    "reason": (reasons.get(c) or {}).get("reason"),
                }
            self.store.save_preload(_now().date().isoformat(), self.preload)
            self.preloaded = True
            self._preload_degraded = False
            log.info("preload done: %d stocks, %d pooled, sentiment=%s (%s)",
                     len(pkg), len(detail), self.sentiment is not None, prev)
        except Exception:                                # noqa: BLE001 — I6: 降级而非阻塞
            self._preload_attempts += 1
            log.exception("preload 失败(第 %d 次)", self._preload_attempts)
            if self._preload_attempts >= self.PRELOAD_MAX_ATTEMPTS:
                self.preload = {}
                self.preloaded = True
                self._preload_degraded = True
                log.error("preload 连续失败，降级为仅自选股核心池")

    def _ths_meta(self) -> dict:
        """同花顺备源名单（60s 缓存）：{code: {"reason": ...}}。失败返回 {}。"""
        import time as _t
        if self._ths_meta_cache is not None and _t.time() - self._ths_ts < 60:
            return self._ths_meta_cache
        try:
            rows = ths_hot()
            self._ths_meta_cache = {r["code"]: {"reason": r["reason"]} for r in rows}
            self._ths_ts = _t.time()
        except Exception:                                # noqa: BLE001
            log.warning("同花顺强势名单拉取失败")
        return self._ths_meta_cache or {}

    def _do_round(self) -> None:
        ts = _now().strftime("%H:%M:%S")                # 轮次开始时刻（核心数据新鲜度锚点）
        params = self.store.get_settings()
        meta: dict = {}
        if self._em_fail >= 2:                           # 东财连续失败 → 同花顺备源
            meta = self._ths_meta()
        codes = build_pool(self.preload, params["watchlist"])
        if meta:
            codes = sorted(set(codes) | set(meta))
        core_failed = False
        try:
            core = fetch_batch(codes)
            self._last_core = core
        except Exception:                                # noqa: BLE001
            core, core_failed = self._last_core, True   # spec §4.7: 保留最后良好核心数据
        sweep = self._sweep
        sweep_age = time.time() - self._sweep_ts
        sweep_stale = (sweep is None
                       or sweep_age > self.sweep_period * self.SWEEP_STALE_FACTOR)
        health = {"tencent": "fail" if core_failed else "ok"}
        health["eastmoney"] = ("ok" if self._em_fail == 0 else "degraded") if not sweep_stale else "degraded"
        health["discovery"] = ("fail" if (sweep_stale and not meta)
                               else "ths" if meta else "eastmoney")
        if self._preload_degraded:
            health["preload"] = "degraded"
        # I8 哨兵：竞价窗口内核心层数据金额全 0 → 字段语义未证实，明示而非伪装
        in_auction = "09:20:00" <= ts < "09:25:30"
        any_amount = any(q.get("amount", 0) > 0 for q in core.values()) if core else bool(sweep)
        health["auction_fields"] = "unknown" if (in_auction and not any_amount) else "ok"
        stale = core_failed or (sweep_stale and not meta)
        rows = merge_rows(core, sweep or [], self.preload, extra_meta=meta)
        ranked = rank(rows, params)
        self.round_no += 1
        self.live.update(self.round_no, ts, ranked, board_stats(ranked), health, stale,
                         sentiment=self.sentiment)
        self.store.save_round(_now().date().isoformat(), ts, self.round_no, ranked, health)

    def _do_finalize(self) -> None:
        today = _now().date().isoformat()
        snap = self.live.snapshot()
        if snap["ts"] is None:
            restored = self.store.latest_round(today)   # I3b: 重启后从库恢复最后一轮
            if restored and restored["rows"]:
                self.live.update(restored["round_no"], restored["ts"], restored["rows"],
                                 {}, restored["health"], True)
                snap = self.live.snapshot()
            else:
                log.error("无轮次数据可定版，跳过（不覆盖已有 final）")
                self.finalized_today = True
                return
        try:                                             # I3a: 定版前重取撮合值
            params = self.store.get_settings()
            codes = build_pool(self.preload, params["watchlist"])
            core = fetch_batch(codes)
            ranked = rank(merge_rows(core, self._sweep or [], self.preload), params)
            if ranked:
                snap = {"ts": _now().strftime("%H:%M:%S"), "rows": ranked}
        except Exception:                                # noqa: BLE001
            log.exception("定版重取失败，退回最后轮次快照")
        self.store.save_final(today, snap["ts"], snap["rows"], self.store.get_settings())
        self.finalized_today = True
        log.info("finalized: %d rows", len(snap["rows"]))

    def _do_settle(self) -> None:
        """15:05 收盘结算（异常上抛由主循环 5s 重试，15:30 后相位放弃）。"""
        today = _now().date().isoformat()
        final = self.store.get_final(today)
        if not final or not final["rows"]:
            self.settled_today = True
            log.info("settle: %s 无定版，跳过", today)
            return
        quotes = fetch_batch([r["code"] for r in final["rows"]])
        out = settle_rows(final["rows"], quotes)
        self.store.save_settle(today, _now().strftime("%H:%M:%S"), out)
        self.settled_today = True
        s = out["summary"]
        log.info("settled: n=%s win_rate=%s avg_ret=%s", s["n"], s["win_rate"], s["avg_ret"])


# api 层读当前相位用（避免循环导入 FastAPI app）
CURRENT_PHASE = "idle"


def _publish_phase(phase: str) -> None:
    global CURRENT_PHASE
    CURRENT_PHASE = phase
