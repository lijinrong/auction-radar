# backend/app/config.py
"""评分参数：默认值 + 校验。参数经 /api/settings 持久化，前端可调。"""
import math
from app.boards import board_of

_KEYS = {"weights", "gap_ranges", "min_amount", "min_vol_ratio", "exclude_st", "exclude_bse",
         "watchlist", "exclude_downtrend", "rally_threshold", "min_prev_amount"}
_BOARDS = {"sh_main", "sz_main", "chinext", "star"}
_WEIGHT_KEYS = {"gap", "amount", "vol_ratio", "pool", "theme", "trend"}

# 一期默认值：用于识别"用户从没改过"的旧存档并迁移到新默认（storage.get_settings）
LEGACY_WEIGHTS = {"gap": 30, "amount": 30, "vol_ratio": 25, "pool": 15}
LEGACY_GAP_RANGES = {"sh_main": [2.0, 7.0], "sz_main": [2.0, 7.0],
                     "chinext": [2.0, 12.0], "star": [2.0, 12.0]}

# 三期默认值依据 research/factor_report.md、gap_types_report.md、theme_ths_report.md
DEFAULT_PARAMS = {
    # 主线/昨涨停/趋势是回测里区分度最高的三项；竞价金额/量比历史不可验，降权保留
    "weights": {"gap": 15, "amount": 15, "vol_ratio": 10, "pool": 25, "theme": 20, "trend": 15},
    # 高开区间：主板 2~7%；20cm 高开 >6% 胜率 <20%，收窄到 2~6%
    "gap_ranges": {
        "sh_main": [2.0, 7.0], "sz_main": [2.0, 7.0],
        "chinext": [2.0, 6.0], "star": [2.0, 6.0],
    },
    "min_amount": 30_000_000,     # 竞价金额 ≥3000 万
    "min_vol_ratio": 5.0,
    "exclude_st": True,
    "exclude_bse": True,
    "watchlist": [],              # 自选股，纯 6 位代码
    "exclude_downtrend": True,    # 过滤 MA20 下方 3% 以上的非昨涨停股（超跌反弹高开）
    "rally_threshold": 0.8,       # 大盘竞价高开中位 ≥ 此值 = 普涨日，只留昨涨停/主线/上升趋势
    "min_prev_amount": 100_000_000,   # 昨日成交额 ≥1 亿（<1 亿胜率 26%）
}


def _is_num(v) -> bool:
    """数值且非 bool、非 NaN/inf。"""
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def validate_params(d: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(d, dict):
        return ["参数必须是对象"]
    missing = _KEYS - set(d)
    if missing:
        errors.append(f"缺少键: {sorted(missing)}")
        return errors
    w = d["weights"]
    if not isinstance(w, dict):
        errors.append("weights 必须是对象")
    else:
        if set(w) != _WEIGHT_KEYS:
            errors.append(f"weights 键应为 {sorted(_WEIGHT_KEYS)}")
        for k, v in w.items():
            if not _is_num(v) or v < 0:
                errors.append(f"权重 {k} 必须是非负数值")
        if _is_num(w.get("gap")) and all(_is_num(x) for x in w.values()) and sum(w.values()) <= 0:
            errors.append("权重之和必须为正")
    gr = d["gap_ranges"]
    if not isinstance(gr, dict):
        errors.append("gap_ranges 必须是对象")
    else:
        if set(gr) != _BOARDS:
            errors.append(f"gap_ranges 键应为 {sorted(_BOARDS)}")
        for b, rng in gr.items():
            if (not isinstance(rng, list) or len(rng) != 2
                    or any(not _is_num(x) for x in rng)
                    or rng[0] >= rng[1] or rng[0] < 0):
                errors.append(f"板块 {b} 的高开区间非法或倒置")
    if not _is_num(d["min_amount"]) or d["min_amount"] <= 0:
        errors.append("min_amount 必须为正数值")
    if not _is_num(d["min_vol_ratio"]) or d["min_vol_ratio"] <= 0:
        errors.append("min_vol_ratio 必须为正数值")
    if not isinstance(d["exclude_st"], bool) or not isinstance(d["exclude_bse"], bool):
        errors.append("exclude_st/exclude_bse 必须是布尔值")
    if not isinstance(d["exclude_downtrend"], bool):
        errors.append("exclude_downtrend 必须是布尔值")
    if not _is_num(d["rally_threshold"]) or d["rally_threshold"] <= 0:
        errors.append("rally_threshold 必须为正数值")
    if not _is_num(d["min_prev_amount"]) or d["min_prev_amount"] < 0:
        errors.append("min_prev_amount 必须为非负数值")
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
        "exclude_downtrend": bool(d["exclude_downtrend"]),
        "rally_threshold": float(d["rally_threshold"]),
        "min_prev_amount": float(d["min_prev_amount"]),
    }


def migrate_params(d: dict) -> dict:
    """旧存档补齐新键：缺的键取默认；权重/高开区间仍是一期默认值（用户没改过）则换成新默认。"""
    if not isinstance(d, dict):
        return d
    out = {**DEFAULT_PARAMS, **d}
    w = d.get("weights")
    if isinstance(w, dict) and set(w) != _WEIGHT_KEYS:
        out["weights"] = (dict(DEFAULT_PARAMS["weights"]) if w == LEGACY_WEIGHTS
                          else {**DEFAULT_PARAMS["weights"], **w})
    if d.get("gap_ranges") == LEGACY_GAP_RANGES:
        out["gap_ranges"] = {k: list(v) for k, v in DEFAULT_PARAMS["gap_ranges"].items()}
    return out
