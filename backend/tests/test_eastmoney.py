# backend/tests/test_eastmoney.py
import json
from datetime import date
from pathlib import Path

import pytest

from app.sources import eastmoney as em

FIX = Path(__file__).parent / "fixtures"


def test_em_get_throttles_serially(monkeypatch):
    """连续两次请求间隔必须 ≥1s：_last_call 刚更新过 → 本次必须 sleep ≥1.0。"""
    stamps = []
    monkeypatch.setattr(em.time, "sleep", lambda s: stamps.append(s))
    monkeypatch.setattr(em, "_transport", lambda url, params: {})
    em._last_call[0] = em.time.time()          # 假装刚请求过
    em.em_get("https://x", {})
    assert stamps and min(stamps) >= 1.0 - 1e-9


def test_clist_sweep_parses_fixture(monkeypatch):
    page = json.loads((FIX / "clist_page.json").read_text())
    # 构造一个只有 1 页的迷你 total，避免测试打 54 个请求
    page["data"]["total"] = len(page["data"]["diff"])
    monkeypatch.setattr(em, "_transport", lambda url, params: page)
    rows = em.clist_sweep()
    assert rows and {"code", "name", "price", "gap_pct", "amount", "vol_ratio"} <= set(rows[0])
    assert all(len(r["code"]) == 6 for r in rows)


def test_zt_pool_mapping():
    d = json.loads((FIX / "ztpool.json").read_text())
    pool = (d.get("data") or {}).get("pool") or []
    if not pool:
        pytest.skip("fixture 无涨停数据（录制日涨停池为空）")
    mapping = em.parse_zt_pool(pool)
    some = next(iter(mapping.items()))
    assert some[1] == "first_board" or some[1].startswith("lianban-")
    l5 = [p for p in pool if p.get("lbc") == 5]
    if l5:
        assert mapping[l5[0]["c"]] == "lianban-5"


def test_is_trading_day_weekend(monkeypatch):
    # 周末必假；周三走真实日历（深交所官方，测试会打一次网络并落缓存）
    monkeypatch.setattr(em, "_month_days", lambda y, m: set() if m == 12 else set())
    assert em.is_trading_day(date(2026, 12, 5)) is False   # 周六：12月日历为空集 → 非交易日


def test_is_trading_day_cached_path(monkeypatch):
    monkeypatch.setattr(em, "_month_days", lambda y, m: {"2026-12-02"})
    assert em.is_trading_day(date(2026, 12, 2)) is True
    assert em.is_trading_day(date(2026, 12, 3)) is False


def test_prev_trading_day(monkeypatch):
    monkeypatch.setattr(em, "_month_days", lambda y, m: {"2026-11-30", "2026-12-01", "2026-12-02"})
    assert em.prev_trading_day(date(2026, 12, 2)) == date(2026, 12, 1)
    assert em.prev_trading_day(date(2026, 12, 1)) == date(2026, 11, 30)

# ── M1/M2 修复：空数据视为失败；畸形行不拖垮整轮 ────────────
def test_clist_null_data_raises(monkeypatch):
    monkeypatch.setattr(em, "_transport", lambda url, params: {"data": None})
    with pytest.raises(RuntimeError):
        em.clist_sweep()

def test_clist_zero_total_raises(monkeypatch):
    monkeypatch.setattr(em, "_transport", lambda url, params: {"data": {"total": 0, "diff": []}})
    with pytest.raises(RuntimeError):
        em.clist_sweep()

def test_parse_zt_pool_guards_bad_lbc():
    mapping = em.parse_zt_pool([{"c": "000001", "lbc": None}, {"c": "000002", "lbc": "3"},
                                {"c": "000003"}])
    assert mapping == {"000001": "first_board", "000002": "lianban-3", "000003": "first_board"}

def test_clist_skips_rows_without_code(monkeypatch):
    page = json.loads((FIX / "clist_page.json").read_text())
    good = page["data"]["diff"][0]
    page1 = {"data": {"total": 2, "diff": [{"f14": "无代码行"}, good]}}
    page2 = {"data": {"total": 2, "diff": []}}          # 第 2 页为空 = 结束
    def fake_transport(url, params):
        return page1 if params["pn"] == 1 else page2
    monkeypatch.setattr(em, "_transport", fake_transport)
    rows = em.clist_sweep()
    assert len(rows) == 1 and len(rows[0]["code"]) == 6

# ── 二期 T3：涨停池明细/炸板池/情绪 ──────────────────────────
def test_zt_pool_detail_shape(monkeypatch):
    detail = {"600000": {"pool": "lianban-3", "lbc": 3, "fund": 8e8, "zbc": 0, "fbt": 93500},
              "600001": {"pool": "first_board", "lbc": 1, "fund": None, "zbc": None, "fbt": None}}
    monkeypatch.setattr(em, "_transport",
                        lambda url, params: {"data": {"pool": [
                            {"c": "600000", "lbc": 3, "fund": 8e8, "zbc": 0, "fbt": 93500},
                            {"c": "600001", "lbc": 1},
                            {"c": "600002", "lbc": "x"}]}})
    m = em.zt_pool_detail("20261202")
    assert m["600000"]["fund"] == 8e8 and m["600000"]["zbc"] == 0
    assert m["600001"] == {"pool": "first_board", "lbc": 1, "fund": None, "zbc": None, "fbt": None}
    assert m["600002"]["lbc"] == 0                     # 畸形 lbc 容错

def test_zt_pool_backcompat(monkeypatch):
    monkeypatch.setattr(em, "_transport",
                        lambda url, params: {"data": {"pool": [{"c": "600000", "lbc": 2}]}})
    assert em.zt_pool("20261202") == {"600000": "lianban-2"}

def test_market_sentiment_shape(monkeypatch):
    detail = {"600000": {"pool": "lianban-3", "lbc": 3, "fund": 1e8, "zbc": 0, "fbt": 93500},
              "600001": {"pool": "first_board", "lbc": 1, "fund": 5e7, "zbc": 1, "fbt": 145500}}
    monkeypatch.setattr(em, "zt_pool_detail", lambda d, _transport=None: detail)
    monkeypatch.setattr(em, "em_zb_pool", lambda d, _transport=None: 1)
    s = em.market_sentiment("20261202")
    assert s["zt_count"] == 2 and s["zb_count"] == 1
    assert s["break_rate"] == round(1 / 3 * 100, 1)
    assert s["max_height"] == 3 and s["ladder"] == {"1": 1, "3": 1}

def test_market_sentiment_failure_returns_none(monkeypatch):
    def boom(d, _t=None):
        raise RuntimeError("down")
    monkeypatch.setattr(em, "zt_pool_detail", boom)
    assert em.market_sentiment("20261202") is None
