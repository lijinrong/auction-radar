# backend/tests/test_collector.py
from app.collector import build_pool, merge_rows, LiveState

PRELOAD = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"},
           "300750": {"prev_close": 200.0, "prev_amount": 5e9, "pool": None}}

def test_build_pool_dedup():
    # 核心池 = 有池标签(600000) + 自选(688017)；pool=None 的 300750 不进池
    assert build_pool(PRELOAD, ["600000", "688017"]) == ["600000", "688017"]
    assert build_pool(PRELOAD, []) == ["600000"]

def test_merge_rows_prefers_core_and_fills_fields():
    core = {"600000": {"name": "浦发银行", "price": 10.5, "prev_close": 10.0,
                       "open": 10.4, "change_pct": 5.0, "amount": 5e7,
                       "vol_ratio": None, "float_mcap": 100.0}}
    sweep = [{"code": "600000", "name": "浦发银行", "price": 10.4, "prev_close": 10.0,
              "gap_pct": 4.0, "amount": 4e7, "vol_ratio": 6.0, "float_mcap": 99.0},
             {"code": "300750", "name": "宁德时代", "price": 210.0, "prev_close": 200.0,
              "gap_pct": 5.0, "amount": 6e8, "vol_ratio": None, "float_mcap": 9000.0}]
    rows = merge_rows(core, sweep, PRELOAD)
    by = {r["code"]: r for r in rows}
    assert by["600000"]["amount"] == 5e7                      # core 优先
    assert by["600000"]["board"] == "sh_main" and by["600000"]["pool"] == "first_board"
    assert by["600000"]["vol_ratio"] == 6.0                   # core 无量比 → 借用 sweep 同股值
    assert by["600000"]["vol_ratio_est"] is False
    est = by["300750"]
    assert est["vol_ratio"] == 6e8 / 5e9 * 240 and est["vol_ratio_est"] is True

def test_merge_rows_sweep_only():
    sweep = [{"code": "688017", "name": "绿的谐波", "price": 220.0, "prev_close": 200.0,
              "gap_pct": 10.0, "amount": 4e7, "vol_ratio": 8.0, "float_mcap": 300.0}]
    rows = merge_rows({}, sweep, {})
    assert rows[0]["board"] == "star" and rows[0]["pool"] is None

def test_merge_rows_stale_core_uses_preload_prev_close():
    # core 行 prev_close 为 0（腾讯字段缺失）时回落预载昨收
    core = {"600000": {"name": "浦发银行", "price": 10.5, "prev_close": 0.0,
                       "open": 10.4, "change_pct": 5.0, "amount": 5e7,
                       "vol_ratio": 8.0, "float_mcap": 100.0}}
    rows = merge_rows(core, [], PRELOAD)
    assert rows[0]["prev_close"] == 10.0

def test_live_state_snapshot_isolated():
    st = LiveState()
    st.update(1, "09:20:10", [{"code": "600000"}], {"sh_main": 1}, {"tencent": "ok"}, False)
    snap = st.snapshot()
    snap["rows"][0]["code"] = "999999"
    assert st.snapshot()["rows"][0]["code"] == "600000"

def test_merge_rows_carries_reason_and_quality():
    preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board",
                          "reason": "算力", "board_quality": 0.9}}
    sweep = [{"code": "300001", "name": "x", "price": 11.0, "prev_close": 10.0,
              "gap_pct": 10.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 30.0}]
    rows = merge_rows({}, sweep, preload, extra_meta={"300001": {"reason": "机器人"}})
    by = {r["code"]: r for r in rows}
    assert by["300001"]["reason"] == "机器人"          # extra_meta 优先
    assert by["300001"]["board_quality"] == 0.5        # 无池信息缺省
    core = {"600000": {"name": "y", "price": 10.5, "prev_close": 10.0, "open": 10.4,
                       "change_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 1.0}}
    rows2 = merge_rows(core, [], preload)
    assert rows2[0]["reason"] == "算力" and rows2[0]["board_quality"] == 0.9


def test_merge_rows_carries_history_factors():
    preload = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "ma20r": 4.2, "prev5": 6.0,
                          "theme": "机器人", "theme_cnt": 7, "theme_streak": 2}}
    core = {"600000": {"name": "y", "price": 10.5, "prev_close": 10.0, "open": 10.4,
                       "change_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0, "float_mcap": 1.0}}
    r = merge_rows(core, [], preload)[0]
    assert (r["ma20r"], r["prev5"], r["theme"], r["theme_cnt"], r["theme_streak"],
            r["prev_amount"]) == (4.2, 6.0, "机器人", 7, 2, 3e8)
    sweep_only = merge_rows({}, [{"code": "300001", "name": "x", "price": 11.0, "prev_close": 10.0,
                                  "gap_pct": 5.0, "amount": 5e7, "vol_ratio": 8.0,
                                  "float_mcap": 30.0}], {})[0]
    assert sweep_only["ma20r"] is None and sweep_only["theme_cnt"] is None
