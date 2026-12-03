# backend/tests/test_scheduler.py
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.scheduler import phase_for

CN = ZoneInfo("Asia/Shanghai")


def at(h, m, s=0, day=2):        # 2026-12-02 周三；day=5 → 周六
    return datetime(2026, 12, day, h, m, s, tzinfo=CN)


@pytest.fixture(autouse=True)
def _fake_calendar(monkeypatch):
    """周三=交易日，周六=非交易日；不打网络。"""
    days = {"2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"}
    monkeypatch.setattr("app.scheduler.is_trading_day",
                        lambda d: d.isoformat() in days)
    from datetime import timedelta
    monkeypatch.setattr("app.scheduler.prev_trading_day", lambda d: d - timedelta(days=1))


def test_phases_on_trading_day():
    assert phase_for(at(9, 0), False, False) == "idle"
    assert phase_for(at(9, 15), False, False) == "preload"
    assert phase_for(at(9, 15), False, True) == "wait"
    assert phase_for(at(9, 22), False, True) == "auction"
    assert phase_for(at(9, 25, 29), False, True) == "auction"
    assert phase_for(at(9, 25, 31), False, True) == "finalize"
    assert phase_for(at(9, 25, 31), True, True) == "done"
    assert phase_for(at(11, 0), True, True) == "done"
    # 服务 9:23 才启动：直接 auction（preload 在轮内补做）
    assert phase_for(at(9, 23), False, False) == "auction"


def test_weekend_is_off():
    assert phase_for(at(9, 22, day=5), False, False) == "off"


def test_do_round_updates_live_and_stale_on_failure(monkeypatch, tmp_path):
    """成功轮次：round_no 递增、不 stale（新契约：sweep 预置，_do_round 不内联扫描）。"""
    import time as _t
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store

    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    sched = Scheduler(store, live)
    sched.preloaded = True
    sched.preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"}}
    sched._sweep = [{"code": "600000", "name": "浦发银行", "price": 10.5, "prev_close": 10.0,
                     "gap_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 100.0}]
    sched._sweep_ts = _t.time()
    monkeypatch.setattr("app.scheduler.fetch_batch",
                        lambda codes: {"600000": {"name": "浦发银行", "price": 10.5,
                                                  "prev_close": 10.0, "open": 10.4,
                                                  "change_pct": 5.0, "amount": 5e7,
                                                  "vol_ratio": None, "float_mcap": 100.0}})
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._do_round()
    snap = live.snapshot()
    assert snap["round_no"] == 1 and snap["stale"] is False
    assert snap["rows"] and snap["health"]["tencent"] == "ok"
    # 失败场景由 test_do_round_core_failure_keeps_last_good / test_do_round_stale_when_sweep_missing_or_old 覆盖


def test_do_finalize_persists(monkeypatch, tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store

    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    live.update(7, "09:25:30", [{"code": "600000", "score": 88.0}], {"sh_main": 1},
                {"tencent": "ok", "eastmoney": "ok"}, False)
    sched = Scheduler(store, live)
    def boom():
        raise RuntimeError("no net at finalize")
    monkeypatch.setattr("app.scheduler.fetch_batch", boom)   # 重取失败 → 退回快照
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 25, 31))
    sched._do_finalize()
    assert sched.finalized_today is True
    rec = store.get_final("2026-12-02")
    assert rec is not None and rec["rows"][0]["code"] == "600000"

# ── 终审 C1：跨日状态必须重置 ─────────────────────────────────
def test_rollover_resets_state(tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    sched.preloaded = True
    sched.finalized_today = True
    sched.round_no = 33
    sched.preload = {"600000": {"pool": "first_board"}}
    sched._rollover("2026-12-03")
    assert sched.preloaded is False and sched.finalized_today is False
    assert sched.round_no == 0 and sched.preload == {}

def test_rollover_marks_finalized_when_final_exists(tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    from app.config import DEFAULT_PARAMS
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    store.save_final("2026-12-02", "09:25:30", [{"code": "600000"}], DEFAULT_PARAMS)
    sched = Scheduler(store, LiveState())
    sched._rollover("2026-12-02")            # 当日已有定版(如重启) → 不再 finalize
    assert sched.finalized_today is True

# ── 终审 C2：日历缓存损坏必须可恢复 ───────────────────────────
def test_calendar_corrupt_cache_recovers(tmp_path, monkeypatch):
    from app.sources import eastmoney as em
    monkeypatch.setenv("AR_DATA_DIR", str(tmp_path))
    (tmp_path / "calendar_cache.json").write_text("{ 半个 JSON")
    calls = []
    def fake_transport(url, params):
        calls.append(params["month"])
        return {"data": [{"jyrq": "2026-12-02", "jybz": "1"}]}
    monkeypatch.setattr(em, "_transport", fake_transport)
    assert em.is_trading_day(date(2026, 12, 2)) is True
    assert calls == ["2026-12"]              # 坏缓存被无视并重拉
    assert em.is_trading_day(date(2026, 12, 5)) is False

# ── 终审 I3：定版的边界 ───────────────────────────────────────
def test_do_finalize_empty_live_skips_without_crash(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())     # live 为空(重启场景)
    def boom():
        raise RuntimeError("no net")
    monkeypatch.setattr("app.scheduler.fetch_batch", boom)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 25, 31))
    sched._do_finalize()                      # 不得抛
    assert sched.finalized_today is True
    assert store.get_final("2026-12-02") is None   # 不写空定版

def test_do_finalize_refetches_final_prices(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    live.update(7, "09:24:00", [{"code": "600000", "score": 50.0}], {"sh_main": 1},
                {"tencent": "ok"}, False)     # 旧轮次(撮合前)
    sched = Scheduler(store, live)
    sched.preloaded = True
    sched.preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"}}
    def fake_fetch(codes):                    # 定版重取:拿到撮合后价格
        return {"600000": {"name": "浦发银行", "price": 10.8, "prev_close": 10.0,
                           "open": 10.4, "change_pct": 6.5, "amount": 9e7,
                           "vol_ratio": 12.0, "float_mcap": 100.0}}
    monkeypatch.setattr("app.scheduler.fetch_batch", fake_fetch)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 25, 31))
    sched._do_finalize()
    rec = store.get_final("2026-12-02")
    assert rec["rows"][0]["gap_pct"] == 6.5   # 用的是重取的撮合值

# ── 终审 I6：预载连续失败要降级而不是阻塞 ─────────────────────
def test_preload_degrades_after_failures(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    def boom():
        raise RuntimeError("tdx down")
    monkeypatch.setattr("app.scheduler.load_prev_day", boom)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 16))
    for _ in range(Scheduler.PRELOAD_MAX_ATTEMPTS):
        sched._do_preload()                   # 不得抛
    assert sched.preloaded is True and sched._preload_degraded is True
    assert sched.preload == {}

# ── 终审 I2/I8：轮次陈旧标记与竞价字段哨兵 ─────────────────────
def _mk_sched(tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    sched = Scheduler(store, live, sweep_period=75)
    sched.preloaded = True
    sched.preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"}}
    return sched, live

def test_do_round_stale_when_sweep_missing_or_old(tmp_path, monkeypatch):
    import time as _t
    sched, live = _mk_sched(tmp_path)
    monkeypatch.setattr("app.scheduler.fetch_batch",
                        lambda codes: {"600000": {"name": "浦发银行", "price": 10.5,
                                                  "prev_close": 10.0, "open": 10.4,
                                                  "change_pct": 5.0, "amount": 5e7,
                                                  "vol_ratio": 8.0, "float_mcap": 100.0}})
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._do_round()                          # 无 sweep → stale
    assert live.snapshot()["stale"] is True
    assert live.snapshot()["health"]["eastmoney"] == "degraded"
    sched._sweep = [{"code": "600000", "name": "浦发银行", "price": 10.5, "prev_close": 10.0,
                     "gap_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 100.0}]
    sched._sweep_ts = _t.time()
    sched._do_round()                          # 新鲜 sweep → 不 stale
    assert live.snapshot()["stale"] is False
    sched._sweep_ts = _t.time() - 75 * 2 - 1   # 超过 2 倍周期 → 陈旧
    sched._do_round()
    assert live.snapshot()["stale"] is True

def test_do_round_auction_fields_sentinel(tmp_path, monkeypatch):
    sched, live = _mk_sched(tmp_path)
    monkeypatch.setattr("app.scheduler.fetch_batch",
                        lambda codes: {"600000": {"name": "浦发银行", "price": 10.0,
                                                  "prev_close": 10.0, "open": 0.0,
                                                  "change_pct": 0.0, "amount": 0,
                                                  "vol_ratio": None, "float_mcap": 100.0}})
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._do_round()
    assert live.snapshot()["health"]["auction_fields"] == "unknown"
    monkeypatch.setattr("app.scheduler._now", lambda: at(10, 0))   # 窗口外不哨兵
    sched._do_round()
    assert live.snapshot()["health"]["auction_fields"] == "ok"

def test_do_round_core_failure_keeps_last_good(tmp_path, monkeypatch):
    import time as _t
    sched, live = _mk_sched(tmp_path)
    good = {"600000": {"name": "浦发银行", "price": 10.5, "prev_close": 10.0, "open": 10.4,
                       "change_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 100.0}}
    monkeypatch.setattr("app.scheduler.fetch_batch", lambda codes: good)
    sched._sweep = []
    sched._sweep_ts = _t.time()
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._do_round()
    def boom():
        raise RuntimeError("net down")
    monkeypatch.setattr("app.scheduler.fetch_batch", boom)
    sched._do_round()
    snap = live.snapshot()
    assert snap["stale"] is True and snap["health"]["tencent"] == "fail"
    assert snap["rows"] and snap["rows"][0]["code"] == "600000"   # 保留最后良好核心数据

# ── 补：定版后/重启后当天数据仍可见 ──────────────────────────
def test_rollover_restores_final_into_live(tmp_path):
    """当天已有定版(重启场景) → 恢复进 LiveState，/api/live 继续可见。"""
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    from app.config import DEFAULT_PARAMS
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    store.save_final("2026-12-02", "09:25:30",
                     [{"code": "600000", "score": 88.0}], DEFAULT_PARAMS)
    live = LiveState()
    sched = Scheduler(store, live)
    sched._rollover("2026-12-02")
    assert sched.finalized_today is True
    snap = live.snapshot()
    assert snap["ts"] == "09:25:30" and snap["rows"][0]["code"] == "600000"
    assert snap["stale"] is False

def test_rollover_clears_yesterday_live(tmp_path):
    """新交易日(尚无定版) → 清掉昨天的内存残留，不会拿旧行配今天的日期。"""
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    live.update(33, "09:25:20", [{"code": "600000", "score": 90.0}], {"sh_main": 1},
                {"tencent": "ok"}, False)            # 昨天的最后一轮
    sched = Scheduler(store, live)
    sched._rollover("2026-12-03")
    snap = live.snapshot()
    assert snap["rows"] == [] and snap["ts"] is None and snap["round_no"] == 0

# ── 二期 T7：settle 相位/预载增强/备源 ────────────────────────
def test_phase_settle_boundaries(monkeypatch):
    monkeypatch.setattr("app.scheduler.is_trading_day", lambda d: True)
    assert phase_for(at(15, 4, 59), True, True) == "done"
    assert phase_for(at(15, 5, 0), True, True) == "settle"
    assert phase_for(at(15, 5, 0), True, True, settled_today=True) == "done"
    assert phase_for(at(15, 30, 1), True, True) == "settle"        # 晚启动仍可补结算
    assert phase_for(at(23, 0), True, True) == "settle"
    assert phase_for(at(15, 10), False, True) == "finalize"        # 未定版先定版


def test_do_settle_persists(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    from app.config import DEFAULT_PARAMS
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    store.save_final("2026-12-03", "09:25:35",
                     [{"code": "600000", "name": "甲", "pool": "lianban-3"}], DEFAULT_PARAMS)
    sched = Scheduler(store, LiveState())
    monkeypatch.setattr("app.scheduler.fetch_batch",
                        lambda codes: {"600000": {"name": "甲", "price": 10.5, "prev_close": 10.0,
                                                  "open": 10.0, "change_pct": 5.0, "amount": 1e7,
                                                  "vol_ratio": None, "float_mcap": 1.0,
                                                  "high": 10.6, "low": 9.9, "limit_up": 11.0}})
    monkeypatch.setattr("app.scheduler._now", lambda: at(15, 6, day=3))
    sched._do_settle()
    assert sched.settled_today is True
    rec = store.get_settle("2026-12-03")
    assert rec["rows"][0]["ret_pct"] == 5.0


def test_do_settle_skips_when_no_final(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    monkeypatch.setattr("app.scheduler._now", lambda: at(15, 6, day=3))
    sched._do_settle()
    assert sched.settled_today is True and store.get_settle("2026-12-03") is None


def _patch_enrich(monkeypatch, ths=None, sentiment=None):
    monkeypatch.setattr("app.scheduler.load_prev_day",
                        lambda d: {"600000": {"name": "甲", "prev_close": 10.0,
                                              "prev_amount": 3e8}})
    monkeypatch.setattr("app.scheduler.zt_pool_detail",
                        lambda d, _transport=None: {"600000": {"pool": "lianban-3", "lbc": 3,
                                                               "fund": 8e8, "zbc": 0,
                                                               "fbt": 93500}})
    if ths is None:
        monkeypatch.setattr("app.scheduler.ths_limit_reason",
                            lambda d, _transport=None: {"600000": {"reason": "算力",
                                                                   "board_type": "换手板",
                                                                   "seal_amount": 6e6}})
    else:
        monkeypatch.setattr("app.scheduler.ths_limit_reason", ths)
    if sentiment is None:
        monkeypatch.setattr("app.scheduler.market_sentiment",
                            lambda d, _transport=None: {"break_rate": 20.0, "max_height": 5,
                                                        "ladder": {"3": 1}, "zt_count": 1,
                                                        "zb_count": 0})
    else:
        monkeypatch.setattr("app.scheduler.market_sentiment", sentiment)


def test_preload_enriches_quality_reason_sentiment(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    _patch_enrich(monkeypatch)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 15))
    sched._do_preload()
    p = sched.preload["600000"]
    assert p["pool"] == "lianban-3" and p["board_quality"] == 1.0
    assert p["reason"] == "算力"
    assert sched.sentiment["max_height"] == 5


def test_preload_tolerates_ths_and_sentiment_failure(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())

    def boom(d, _transport=None):
        raise RuntimeError("ths down")
    _patch_enrich(monkeypatch, ths=boom, sentiment=boom)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 15))
    sched._do_preload()
    assert sched.preloaded is True                      # 不阻塞
    p = sched.preload["600000"]
    assert p["reason"] is None and p["board_quality"] == 1.0
    assert sched.sentiment is None


def test_do_round_ths_fallback_merges_into_core(tmp_path, monkeypatch):
    import time as _t
    sched, live = _mk_sched(tmp_path)
    sched._em_fail = 3                                  # 东财挂 → 触发备源
    monkeypatch.setattr("app.scheduler.ths_hot",
                        lambda date=None: [{"code": "300760", "name": "备源股",
                                            "reason": "机器人"}])

    def fake_fetch(codes):
        assert "300760" in codes                        # 名单并入了核心 fetch
        return {"600000": {"name": "浦发银行", "price": 10.5, "prev_close": 10.0, "open": 10.4,
                           "change_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 100.0},
                "300760": {"name": "备源股", "price": 21.0, "prev_close": 20.0, "open": 21.0,
                           "change_pct": 5.0, "amount": 4e7, "vol_ratio": 9.0, "float_mcap": 30.0}}
    monkeypatch.setattr("app.scheduler.fetch_batch", fake_fetch)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._sweep = []
    sched._sweep_ts = _t.time()
    sched._do_round()
    snap = live.snapshot()
    by = {r["code"]: r for r in snap["rows"]}
    assert "300760" in by and by["300760"]["reason"] == "机器人"
    assert snap["health"]["discovery"] == "ths"
    assert snap["sentiment"] is None                    # 未预载时为 None 不崩


# ── 三期：历史因子预载 + 大盘基准 ─────────────────────────────
def test_preload_attaches_trend_and_theme(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    _patch_enrich(monkeypatch)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 15))
    sched._do_preload()
    p = sched.preload["600000"]
    assert p["ma20r"] == 0.0 and p["prev5"] == 0.0     # 21 天同价
    assert p["theme"] == "算力" and p["theme_cnt"] == 1
    assert sched.market_sample == ["600000"]
    assert store.get_daily("closes", "2026-12-01") == {"600000": 10.0}
    # 第二次预载走缓存，不再下载
    monkeypatch.setattr("app.scheduler.load_prev_day",
                        lambda d: (_ for _ in ()).throw(AssertionError("should hit cache"))
                        if d != "2026-12-01" else {"600000": {"name": "甲", "prev_close": 10.0,
                                                               "prev_amount": 3e8}})
    sched._do_preload()
    assert sched.preload["600000"]["ma20r"] == 0.0


def test_preload_history_failure_is_neutral(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    _patch_enrich(monkeypatch)
    monkeypatch.setattr(Scheduler, "_warm_history",
                        lambda self, b: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 15))
    sched._do_preload()
    assert sched.preloaded is True
    assert sched.preload["600000"]["ma20r"] is None and sched.preload["600000"]["theme"] is None


def test_do_round_measures_market_and_filters_rally(tmp_path, monkeypatch):
    import time as _t
    sched, live = _mk_sched(tmp_path)
    sched.preload["600001"] = {"prev_close": 10.0, "prev_amount": 3e8, "pool": None, "ma20r": 1.0}
    sched.market_sample = [f"{i:06d}" for i in range(100, 160)]
    q = lambda gap: {"name": "s", "price": 10.0 * (1 + gap / 100), "prev_close": 10.0,
                     "open": 10.0, "change_pct": gap, "amount": 5e7, "vol_ratio": 8.0,
                     "float_mcap": 100.0}

    def fake_fetch(codes):
        if codes and codes[0] == "000100":
            return {c: q(1.2) for c in codes}         # 大盘样本普涨 1.2%
        return {"600000": q(5.0), "600001": q(5.0)}
    monkeypatch.setattr("app.scheduler.fetch_batch", fake_fetch)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 22))
    sched._sweep = []
    sched._sweep_ts = _t.time()
    sched._do_round()
    snap = live.snapshot()
    assert snap["market"] == {"gap": 1.2, "rally": True, "threshold": 0.8}
    assert [r["code"] for r in snap["rows"]] == ["600000"]   # 600001 非强势被普涨日过滤
    assert snap["rows"][0]["rel_gap"] == 3.8


def test_trading_days_back_falls_back_to_weekdays(tmp_path, monkeypatch):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    sched = Scheduler(store, LiveState())
    monkeypatch.setattr("app.scheduler.prev_trading_day",
                        lambda d: (_ for _ in ()).throw(RuntimeError("szse down")))
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 15))     # 周三
    assert sched._trading_days_back(4) == ["2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01"]


def test_rollover_restores_board_stats_and_market(tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store
    from app.config import DEFAULT_PARAMS
    store = Store(str(tmp_path / "t.db")); store.init_schema()
    mk = {"gap": 1.1, "rally": True, "threshold": 0.8}
    store.save_final("2026-12-02", "09:25:30",
                     [{"code": "600000", "board": "sh_main"}, {"code": "300001", "board": "chinext"}],
                     {**DEFAULT_PARAMS, "market": mk})
    live = LiveState()
    Scheduler(store, live)._rollover("2026-12-02")
    snap = live.snapshot()
    assert snap["board_stats"] == {"sh_main": 1, "chinext": 1} and snap["market"] == mk
