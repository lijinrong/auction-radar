# backend/app/scoring.py
"""评分引擎：硬过滤 + 四维加权评分。纯函数。"""
import math

_AMOUNT_LO, _AMOUNT_HI = 3e7, 5e8      # 金额强度 log 映射区间：3000万~5亿
_RATIO_LO, _RATIO_HI = 5.0, 30.0       # 量比强度线性映射区间
_POOL_SCORES = {"first_board": 60.0}


def estimate_vol_ratio(amount: float, prev_day_amount: float | None) -> float | None:
    """竞价额/昨日全天额 × 240 —— 把竞价视作首分钟口径的近似量比。"""
    if not prev_day_amount or prev_day_amount <= 0 or not amount:
        return None
    return amount / prev_day_amount * 240.0


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _pool_score(pool: str | None) -> float:
    if not pool:
        return 0.0
    if pool.startswith("lianban-"):
        try:
            n = int(pool.split("-")[1])
        except (IndexError, ValueError):
            return 0.0                          # 畸形标签不崩，按无加成
        return min(40.0 + n * 20.0, 100.0)     # 2板=80, ≥3板=100
    return _POOL_SCORES.get(pool, 0.0)


def score_row(row: dict, params: dict) -> dict:
    out = dict(row)
    board, gap, amount, vr = row["board"], row["gap_pct"], row["amount"], row["vol_ratio"]
    gr = params["gap_ranges"].get(board)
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
    gap_s = _clamp01((gap - gr[0]) / (gr[1] - gr[0])) * 100 if gr and gr[1] > gr[0] else 0.0
    amount_s = _clamp01((math.log10(max(amount, 1)) - math.log10(_AMOUNT_LO))
                        / (math.log10(_AMOUNT_HI) - math.log10(_AMOUNT_LO))) * 100
    ratio_s = _clamp01((vr - _RATIO_LO) / (_RATIO_HI - _RATIO_LO)) * 100 if vr else 0.0
    pool_s = _pool_score(row.get("pool")) * (0.8 + row.get("board_quality", 0.5) * 0.4)
    w = params["weights"]
    score = (w["gap"] * gap_s + w["amount"] * amount_s
             + w["vol_ratio"] * ratio_s + w["pool"] * pool_s) / sum(w.values())
    out.update({"score": round(score, 1) if reason is None else 0.0,
                "breakdown": {"gap": round(gap_s, 1), "amount": round(amount_s, 1),
                              "vol_ratio": round(ratio_s, 1), "pool": round(pool_s, 1)},
                "reject_reason": reason})
    return out


def rank(rows: list, params: dict) -> list:
    scored = [score_row(r, params) for r in rows]
    passed = [r for r in scored if r["reject_reason"] is None]
    passed.sort(key=lambda r: r["score"], reverse=True)
    return passed[:100]


def board_stats(ranked: list) -> dict:
    stats: dict = {}
    for r in ranked:
        stats[r["board"]] = stats.get(r["board"], 0) + 1
    return stats
