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
