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

def test_20cm_board_wider_range():
    r = score_row(row(board="chinext", gap_pct=10.0), DEFAULT_PARAMS)
    assert r["reject_reason"] is None                        # 创业板 2~12% 内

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
    r = score_row(row(gap_pct=7.0, amount=5e8, vol_ratio=30.0, pool="lianban-3"), DEFAULT_PARAMS)
    assert 0 <= r["score"] <= 100
    assert set(r["breakdown"]) == {"gap", "amount", "vol_ratio", "pool"}
    assert r["breakdown"]["gap"] == 100.0                    # 区间顶点
    assert r["breakdown"]["pool"] == 100.0                    # 3 板及以上

def test_pool_bonus_ordering():
    none = score_row(row(), DEFAULT_PARAMS)["breakdown"]["pool"]
    first = score_row(row(pool="first_board"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l2 = score_row(row(pool="lianban-2"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l4 = score_row(row(pool="lianban-4"), DEFAULT_PARAMS)["breakdown"]["pool"]
    assert none < first < l2 < l4 == 100.0

def test_score_row_does_not_mutate_input():
    r = row()
    before = dict(r)
    score_row(r, DEFAULT_PARAMS)
    assert r == before

def test_rank_sorts_desc_and_filters():
    rows = [row(code="600001", gap_pct=3.0), row(code="600002", gap_pct=6.9),
            row(code="600003", gap_pct=1.0)]                 # 600003 被 gap 过滤
    out = rank(rows, DEFAULT_PARAMS)
    assert [x["code"] for x in out] == ["600002", "600001"]
    assert board_stats(out) == {"sh_main": 2}

# ── M2 修复：畸形 pool/名称不崩 ──────────────────────────────
def test_pool_score_bad_format_does_not_crash():
    assert score_row(row(pool="lianban-"), DEFAULT_PARAMS)["breakdown"]["pool"] == 0.0
    assert score_row(row(pool="lianban-3.0"), DEFAULT_PARAMS)["breakdown"]["pool"] == 0.0

def test_name_none_is_safe():
    r = row(); r["name"] = None
    assert score_row(r, DEFAULT_PARAMS)["reject_reason"] is None

def test_board_quality_multiplier_and_regression():
    base = row(gap_pct=7.0, amount=5e8, vol_ratio=30.0, pool="lianban-3")
    old = score_row(base, DEFAULT_PARAMS)             # 无 board_quality 字段
    same = score_row({**base, "board_quality": 0.5}, DEFAULT_PARAMS)
    assert old["score"] == same["score"]              # 缺省=1.0 系数,一期不变
    good = score_row({**base, "board_quality": 1.0}, DEFAULT_PARAMS)
    bad = score_row({**base, "board_quality": 0.0}, DEFAULT_PARAMS)
    assert bad["score"] < same["score"] < good["score"]
