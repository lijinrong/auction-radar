# backend/tests/test_scheduler.py
from datetime import datetime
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
    """采集失败 → stale=True 且保留可解析的部分；成功 → round_no 递增。"""
    from app.collector import LiveState
    from app.scheduler import Scheduler
    from app.storage import Store

    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    sched = Scheduler(store, live, sweep_period=10**9)
    sched.preloaded = True
    sched.preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"}}

    sweep = [{"code": "600000", "name": "浦发银行", "price": 10.5, "prev_close": 10.0,
              "gap_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 100.0}]
    monkeypatch.setattr("app.scheduler.fetch_batch",
                        lambda codes: {"600000": {"name": "浦发银行", "price": 10.5,
                                                  "prev_close": 10.0, "open": 10.4,
                                                  "change_pct": 5.0, "amount": 5e7,
                                                  "vol_ratio": None, "float_mcap": 100.0}})
    monkeypatch.setattr("app.scheduler.clist_sweep", lambda: sweep)
    sched._do_round()
    snap = live.snapshot()
    assert snap["round_no"] == 1 and snap["stale"] is False
    assert snap["rows"] and snap["health"]["tencent"] == "ok"

    # 两层都挂 → stale=True，保留上一轮数据
    def boom():
        raise RuntimeError("net down")
    monkeypatch.setattr("app.scheduler.fetch_batch", boom)
    monkeypatch.setattr("app.scheduler.clist_sweep", boom)
    sched._do_round()
    snap2 = live.snapshot()
    assert snap2["round_no"] == 2 and snap2["stale"] is True
    assert snap2["rows"] and snap2["health"]["tencent"] == "fail"


def test_do_finalize_persists(monkeypatch, tmp_path):
    from app.collector import LiveState
    from app.scheduler import Scheduler, _now
    from app.storage import Store

    store = Store(str(tmp_path / "t.db")); store.init_schema()
    live = LiveState()
    live.update(7, "09:25:30", [{"code": "600000", "score": 88.0}], {"sh_main": 1},
                {"tencent": "ok", "eastmoney": "ok"}, False)
    sched = Scheduler(store, live)
    monkeypatch.setattr("app.scheduler._now", lambda: at(9, 25, 31))
    sched._do_finalize()
    assert sched.finalized_today is True
    rec = store.get_final("2026-12-02")
    assert rec is not None and rec["rows"][0]["code"] == "600000"
