# backend/app/scoring.py
"""评分引擎：硬过滤 + 六维加权评分。纯函数。

三期依据 research/ 回测改版（2026-11-04~12-03）：
- 高开：改用"相对大盘"的高开，区间中段满分、两端递减（高开越多越容易低走）；
- 池加成：首板最好（胜率 70.8%），连板次之 —— 原"板数越高分越高"方向反了；
  封板质量公式回测方向相反，暂不参与评分；
- 新增 主线（同花顺题材昨日涨停家数+持续性）与 趋势（MA20 位置 + 近 5 日涨幅）两维；
- 新增硬过滤：下降趋势（非昨涨停）、普涨日弱势、昨日成交额过低。
"""
import math

_AMOUNT_LO, _AMOUNT_HI = 3e7, 5e8      # 金额强度 log 映射区间：3000万~5亿
_RATIO_LO, _RATIO_HI = 5.0, 30.0       # 量比强度线性映射区间
_DOWNTREND_MA20R = -3.0                # 昨收低于 MA20 3% 以上 = 下降趋势
_UPTREND_MA20R = 3.0
_MAIN_THEME_CNT = 3                    # 所属题材昨日涨停 ≥3 只 = 主线


def estimate_vol_ratio(amount: float, prev_day_amount: float | None) -> float | None:
    """竞价额/昨日全天额 × 240 —— 把竞价视作首分钟口径的近似量比。"""
    if not prev_day_amount or prev_day_amount <= 0 or not amount:
        return None
    return amount / prev_day_amount * 240.0


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _lerp(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x1 == x0:
        return y1
    return y0 + (y1 - y0) * _clamp01((x - x0) / (x1 - x0))


def _pool_score(pool: str | None) -> float:
    """首板 100 > 2 板 85 > ≥3 板 75（回测：首板胜率 70.8%，2 板 57.8%，3 板+ 57.1%）。"""
    if not pool:
        return 0.0
    if pool == "first_board":
        return 100.0
    if pool.startswith("lianban-"):
        try:
            n = int(pool.split("-")[1])
        except (IndexError, ValueError):
            return 0.0                          # 畸形标签不崩，按无加成
        return 85.0 if n <= 2 else 75.0
    return 0.0


def _gap_score(rel_gap: float, rng: list | None) -> float:
    """相对高开在板块区间内的位置：前 20% 爬坡(50→100)，20%~70% 满分，之后降到 40。"""
    if not rng or rng[1] <= rng[0]:
        return 0.0
    f = (rel_gap - rng[0]) / (rng[1] - rng[0])
    if f < 0:
        return _lerp(f, -0.5, 0.0, 0.0, 50.0)
    if f < 0.2:
        return _lerp(f, 0.0, 0.2, 50.0, 100.0)
    if f <= 0.7:
        return 100.0
    return _lerp(f, 0.7, 1.0, 100.0, 40.0)


def _theme_score(cnt: int | None, streak: int | None) -> float:
    """所属题材昨日涨停家数：0→0，1~2→40，3~5→70，≥6→100；主线持续 ≥1 天 +15。"""
    if cnt is None:
        return 0.0
    base = 0.0 if cnt <= 0 else 40.0 if cnt < 3 else 70.0 if cnt < 6 else 100.0
    if cnt >= _MAIN_THEME_CNT and (streak or 0) >= 1:
        base += 15.0
    return min(base, 100.0)


def _trend_score(ma20r: float | None, prev5: float | None, pool: str | None) -> float:
    """MA20 位置 60% + 近 5 日涨幅 40%；昨涨停直接满分；无历史 → 中性 50。"""
    if pool:
        return 100.0
    if ma20r is None and prev5 is None:
        return 50.0
    ma_s = 50.0 if ma20r is None else (
        _lerp(ma20r, -6.0, 0.0, 0.0, 50.0) if ma20r < 0 else _lerp(ma20r, 0.0, 10.0, 50.0, 100.0))
    p5_s = 50.0 if prev5 is None else (
        _lerp(prev5, -8.0, 0.0, 0.0, 45.0) if prev5 < 0 else _lerp(prev5, 0.0, 20.0, 45.0, 100.0))
    return 0.6 * ma_s + 0.4 * p5_s


def _strong_in_rally(row: dict) -> bool:
    """普涨日只认：昨涨停 / 主线且站上 MA20 / 上升趋势。"""
    if row.get("pool"):
        return True
    ma20r = row.get("ma20r")
    if (row.get("theme_cnt") or 0) >= _MAIN_THEME_CNT and ma20r is not None and ma20r >= 0:
        return True
    return ma20r is not None and ma20r >= _UPTREND_MA20R


def score_row(row: dict, params: dict, market_gap: float | None = None) -> dict:
    out = dict(row)
    board, gap, amount, vr = row["board"], row["gap_pct"], row["amount"], row["vol_ratio"]
    gr = params["gap_ranges"].get(board)
    ma20r, pool = row.get("ma20r"), row.get("pool")
    prev_amount = row.get("prev_amount")
    rally = market_gap is not None and market_gap >= params.get("rally_threshold", 99)
    reason: str | None = None
    if gr is not None and not (gr[0] <= gap <= gr[1]):
        reason = "gap"          # 无区间的板块（bse）不做 gap 约束，交给 bse 开关
    elif amount < params["min_amount"]:
        reason = "amount"
    elif vr is None or vr < params["min_vol_ratio"]:
        reason = "vol_ratio"
    elif params["exclude_st"] and "ST" in (row.get("name") or "").upper():
        reason = "st"
    elif params["exclude_bse"] and board == "bse":
        reason = "bse"
    elif prev_amount is not None and prev_amount < params.get("min_prev_amount", 0):
        reason = "liquidity"
    elif (params.get("exclude_downtrend") and not pool
          and ma20r is not None and ma20r <= _DOWNTREND_MA20R):
        reason = "downtrend"
    elif rally and not _strong_in_rally(row):
        reason = "rally"
    rel_gap = gap - (market_gap or 0.0)
    gap_s = _gap_score(rel_gap, gr)
    amount_s = _clamp01((math.log10(max(amount, 1)) - math.log10(_AMOUNT_LO))
                        / (math.log10(_AMOUNT_HI) - math.log10(_AMOUNT_LO))) * 100
    ratio_s = _clamp01((vr - _RATIO_LO) / (_RATIO_HI - _RATIO_LO)) * 100 if vr else 0.0
    pool_s = _pool_score(pool)
    theme_s = _theme_score(row.get("theme_cnt"), row.get("theme_streak"))
    trend_s = _trend_score(ma20r, row.get("prev5"), pool)
    w = params["weights"]
    parts = {"gap": gap_s, "amount": amount_s, "vol_ratio": ratio_s,
             "pool": pool_s, "theme": theme_s, "trend": trend_s}
    total_w = sum(w.get(k, 0) for k in parts) or 1
    score = sum(w.get(k, 0) * v for k, v in parts.items()) / total_w
    out.update({"score": round(score, 1) if reason is None else 0.0,
                "breakdown": {k: round(v, 1) for k, v in parts.items()},
                "rel_gap": round(rel_gap, 2),
                "reject_reason": reason})
    return out


def rank(rows: list, params: dict, market_gap: float | None = None) -> list:
    scored = [score_row(r, params, market_gap) for r in rows]
    passed = [r for r in scored if r["reject_reason"] is None]
    passed.sort(key=lambda r: r["score"], reverse=True)
    return passed[:100]


def board_stats(ranked: list) -> dict:
    stats: dict = {}
    for r in ranked:
        b = r.get("board", "unknown")
        stats[b] = stats.get(b, 0) + 1
    return stats
