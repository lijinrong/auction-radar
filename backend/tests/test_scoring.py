# backend/tests/test_scoring.py
from app.scoring import estimate_vol_ratio, score_row, rank, board_stats
from app.config import DEFAULT_PARAMS


def row(**kw):
    base = {"code": "600000", "name": "测试股份", "board": "sh_main", "price": 10.5,
            "prev_close": 10.0, "gap_pct": 5.0, "amount": 8e7, "vol_ratio": 8.0,
            "vol_ratio_est": False, "float_mcap": 50.0, "pool": None}
    base.update(kw)
    return base

def test_estimate_vol_ratio():
    assert estimate_vol_ratio(3e7, 3e8) == 24.0      # 3000万/3亿×240
    assert estimate_vol_ratio(3e7, None) is None
    assert estimate_vol_ratio(3e7, 0) is None

def test_hard_filter_gap_out_of_range():
    r = score_row(row(gap_pct=1.0), DEFAULT_PARAMS)          # 高开 1% < 2%
    assert r["reject_reason"] == "gap"
    r2 = score_row(row(gap_pct=8.0), DEFAULT_PARAMS)         # 主板 >7%
    assert r2["reject_reason"] == "gap"

def test_20cm_board_range_narrowed():
    assert score_row(row(board="chinext", gap_pct=5.0), DEFAULT_PARAMS)["reject_reason"] is None
    assert score_row(row(board="chinext", gap_pct=10.0), DEFAULT_PARAMS)["reject_reason"] == "gap"

def test_hard_filter_amount_and_ratio():
    assert score_row(row(amount=2e7), DEFAULT_PARAMS)["reject_reason"] == "amount"
    assert score_row(row(vol_ratio=3.0), DEFAULT_PARAMS)["reject_reason"] == "vol_ratio"
    assert score_row(row(vol_ratio=None), DEFAULT_PARAMS)["reject_reason"] == "vol_ratio"

def test_excludes_st_and_bse():
    assert score_row(row(name="ST测试"), DEFAULT_PARAMS)["reject_reason"] == "st"
    assert score_row(row(name="*ST测试"), DEFAULT_PARAMS)["reject_reason"] == "st"
    assert score_row(row(board="bse", code="920982"), DEFAULT_PARAMS)["reject_reason"] == "bse"
    ok = {**DEFAULT_PARAMS, "exclude_bse": False}
    assert score_row(row(board="bse", code="920982"), ok)["reject_reason"] is None

def test_score_bounds_and_breakdown():
    r = score_row(row(gap_pct=4.0, amount=5e8, vol_ratio=30.0, pool="first_board"), DEFAULT_PARAMS)
    assert 0 <= r["score"] <= 100
    assert set(r["breakdown"]) == {"gap", "amount", "vol_ratio", "pool", "theme", "trend"}
    assert r["breakdown"]["gap"] == 100.0                    # 区间中段满分
    assert r["breakdown"]["pool"] == 100.0                   # 首板满分
    assert r["breakdown"]["trend"] == 100.0                  # 昨涨停趋势满分

def test_gap_score_is_plateau_not_monotonic():
    s = lambda g: score_row(row(gap_pct=g), DEFAULT_PARAMS)["breakdown"]["gap"]
    assert s(2.0) < s(4.0) == s(5.0) == 100.0                # 爬坡 → 满分
    assert s(7.0) < s(5.0)                                   # 高开过多递减

def test_pool_bonus_ordering():
    none = score_row(row(), DEFAULT_PARAMS)["breakdown"]["pool"]
    first = score_row(row(pool="first_board"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l2 = score_row(row(pool="lianban-2"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l4 = score_row(row(pool="lianban-4"), DEFAULT_PARAMS)["breakdown"]["pool"]
    assert none == 0.0 and first == 100.0 > l2 > l4 > none    # 回测：首板最好

def test_score_row_does_not_mutate_input():
    r = row()
    before = dict(r)
    score_row(r, DEFAULT_PARAMS)
    assert r == before

def test_rank_sorts_desc_and_filters():
    rows = [row(code="600001", gap_pct=6.9), row(code="600002", gap_pct=4.5),
            row(code="600003", gap_pct=1.0)]                 # 600003 被 gap 过滤
    out = rank(rows, DEFAULT_PARAMS)
    assert [x["code"] for x in out] == ["600002", "600001"]  # 高开适中 > 高开过多
    assert board_stats(out) == {"sh_main": 2}

# ── M2 修复：畸形 pool/名称不崩 ──────────────────────────────
def test_pool_score_bad_format_does_not_crash():
    assert score_row(row(pool="lianban-"), DEFAULT_PARAMS)["breakdown"]["pool"] == 0.0
    assert score_row(row(pool="lianban-3.0"), DEFAULT_PARAMS)["breakdown"]["pool"] == 0.0

def test_name_none_is_safe():
    r = row(); r["name"] = None
    assert score_row(r, DEFAULT_PARAMS)["reject_reason"] is None

def test_board_quality_no_longer_affects_score():
    base = row(pool="lianban-3")
    a = score_row({**base, "board_quality": 1.0}, DEFAULT_PARAMS)["score"]
    b = score_row({**base, "board_quality": 0.0}, DEFAULT_PARAMS)["score"]
    assert a == b                                     # 回测方向相反，暂不参与评分


# ── 三期：趋势 / 主线 / 普涨日 / 流动性 ────────────────────────
def test_downtrend_filtered_unless_pool():
    assert score_row(row(ma20r=-5.0), DEFAULT_PARAMS)["reject_reason"] == "downtrend"
    assert score_row(row(ma20r=-5.0, pool="first_board"), DEFAULT_PARAMS)["reject_reason"] is None
    assert score_row(row(ma20r=-2.0), DEFAULT_PARAMS)["reject_reason"] is None
    off = {**DEFAULT_PARAMS, "exclude_downtrend": False}
    assert score_row(row(ma20r=-5.0), off)["reject_reason"] is None

def test_missing_history_is_neutral_not_filtered():
    r = score_row(row(), DEFAULT_PARAMS)              # 无 ma20r/prev5/theme/prev_amount
    assert r["reject_reason"] is None
    assert r["breakdown"]["trend"] == 50.0 and r["breakdown"]["theme"] == 0.0

def test_liquidity_filter():
    assert score_row(row(prev_amount=5e7), DEFAULT_PARAMS)["reject_reason"] == "liquidity"
    assert score_row(row(prev_amount=3e8), DEFAULT_PARAMS)["reject_reason"] is None

def test_theme_score_ordering_and_streak():
    t = lambda **kw: score_row(row(**kw), DEFAULT_PARAMS)["breakdown"]["theme"]
    assert t() == 0.0
    assert t(theme_cnt=0) < t(theme_cnt=2) < t(theme_cnt=4) < t(theme_cnt=8) == 100.0
    assert t(theme_cnt=4, theme_streak=2) > t(theme_cnt=4, theme_streak=0)

def test_trend_score_ordering():
    t = lambda **kw: score_row(row(**kw), DEFAULT_PARAMS)["breakdown"]["trend"]
    assert t(ma20r=-2.0, prev5=-3.0) < t(ma20r=1.0, prev5=2.0) < t(ma20r=8.0, prev5=15.0)

def test_relative_gap_uses_market_baseline():
    # 大盘高开 1.5%：个股高开 4% 相对只有 2.5%，落在爬坡段
    r0 = score_row(row(gap_pct=4.0), DEFAULT_PARAMS, market_gap=0.0)
    r1 = score_row(row(gap_pct=4.0, ma20r=5.0), DEFAULT_PARAMS, market_gap=1.5)
    assert r1["rel_gap"] == 2.5 and r1["breakdown"]["gap"] < r0["breakdown"]["gap"]

def test_rally_day_keeps_only_strong():
    mg = 1.0                                          # ≥ rally_threshold 0.8
    assert score_row(row(ma20r=1.0), DEFAULT_PARAMS, mg)["reject_reason"] == "rally"
    assert score_row(row(ma20r=4.0), DEFAULT_PARAMS, mg)["reject_reason"] is None        # 上升趋势
    assert score_row(row(pool="first_board"), DEFAULT_PARAMS, mg)["reject_reason"] is None
    assert score_row(row(ma20r=0.5, theme_cnt=5), DEFAULT_PARAMS, mg)["reject_reason"] is None  # 主线
    assert score_row(row(ma20r=1.0), DEFAULT_PARAMS, 0.5)["reject_reason"] is None      # 非普涨日

def test_rank_passes_market_gap():
    rows = [row(code="600001", ma20r=1.0), row(code="600002", pool="first_board")]
    assert [x["code"] for x in rank(rows, DEFAULT_PARAMS, 1.2)] == ["600002"]
