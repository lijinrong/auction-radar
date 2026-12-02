# backend/app/config.py
"""评分参数：默认值 + 校验。参数经 /api/settings 持久化，前端可调。"""
from app.boards import board_of

_KEYS = {"weights", "gap_ranges", "min_amount", "min_vol_ratio", "exclude_st", "exclude_bse", "watchlist"}
_BOARDS = {"sh_main", "sz_main", "chinext", "star"}
_WEIGHT_KEYS = {"gap", "amount", "vol_ratio", "pool"}

DEFAULT_PARAMS = {
    "weights": {"gap": 30, "amount": 30, "vol_ratio": 25, "pool": 15},
    # 高开区间按板块区分：主板 10cm 2~7%，创业/科创 20cm 2~12%
    "gap_ranges": {
        "sh_main": [2.0, 7.0], "sz_main": [2.0, 7.0],
        "chinext": [2.0, 12.0], "star": [2.0, 12.0],
    },
    "min_amount": 30_000_000,     # 竞价金额 ≥3000 万
    "min_vol_ratio": 5.0,
    "exclude_st": True,
    "exclude_bse": True,
    "watchlist": [],              # 自选股，纯 6 位代码
}


def validate_params(d: dict) -> list[str]:
    errors: list[str] = []
    missing = _KEYS - set(d)
    if missing:
        errors.append(f"缺少键: {sorted(missing)}")
        return errors
    w = d["weights"]
    if set(w) != _WEIGHT_KEYS:
        errors.append(f"weights 键应为 {sorted(_WEIGHT_KEYS)}")
    for k, v in w.items():
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            errors.append(f"权重 {k} 不能为负")
    if sum(w.values()) <= 0:
        errors.append("权重之和必须为正")
    gr = d["gap_ranges"]
    if set(gr) != _BOARDS:
        errors.append(f"gap_ranges 键应为 {sorted(_BOARDS)}")
    for b, rng in gr.items():
        if (not isinstance(rng, list) or len(rng) != 2
                or any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in rng)
                or rng[0] >= rng[1] or rng[0] < 0):
            errors.append(f"板块 {b} 的高开区间非法或倒置")
    if not isinstance(d["min_amount"], (int, float)) or d["min_amount"] <= 0:
        errors.append("min_amount 必须为正")
    if not isinstance(d["min_vol_ratio"], (int, float)) or d["min_vol_ratio"] <= 0:
        errors.append("min_vol_ratio 必须为正")
    if not isinstance(d["exclude_st"], bool) or not isinstance(d["exclude_bse"], bool):
        errors.append("exclude_st/exclude_bse 必须是布尔值")
    wl = d["watchlist"]
    if not isinstance(wl, list) or any(board_of(str(c)) == "unknown" for c in wl):
        errors.append("watchlist 必须是合法 6 位代码列表")
    return errors


def params_from_dict(d: dict) -> dict:
    errors = validate_params(d)
    if errors:
        raise ValueError("\n".join(errors))
    return {
        "weights": dict(d["weights"]),
        "gap_ranges": {k: list(v) for k, v in d["gap_ranges"].items()},
        "min_amount": float(d["min_amount"]),
        "min_vol_ratio": float(d["min_vol_ratio"]),
        "exclude_st": bool(d["exclude_st"]),
        "exclude_bse": bool(d["exclude_bse"]),
        "watchlist": [str(c).strip() for c in d["watchlist"]],
    }
