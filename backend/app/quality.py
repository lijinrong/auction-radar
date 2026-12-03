# backend/app/quality.py
"""昨板质量分：封板时间/炸板次数/封板资金 → [0,1]（spec §3-F2 公式）。"""
import math

_FBT_EARLY, _FBT_LATE = 93500, 143000      # HHMMSS：09:35 前=1.0，14:30 后=0.2
_FUND_HI, _FUND_LO = 5e8, 5e7


def board_quality(fbt, zbc, fund) -> float:
    """字段缺失各按 0.5 计；封板时间 0.4 / 炸板 0.35 / 封板资金 0.25 加权。"""
    t_score = 0.5
    if fbt is not None:
        if fbt <= _FBT_EARLY:
            t_score = 1.0
        elif fbt >= _FBT_LATE:
            t_score = 0.2
        else:
            t_score = 1.0 - 0.8 * (fbt - _FBT_EARLY) / (_FBT_LATE - _FBT_EARLY)
    z_score = 0.5
    if zbc is not None:
        z_score = max(0.0, 1.0 - 0.25 * zbc)
    f_score = 0.5
    if fund is not None:
        if fund >= _FUND_HI:
            f_score = 1.0
        elif fund <= _FUND_LO:
            f_score = 0.2
        else:
            f_score = 0.2 + 0.8 * (math.log10(fund) - math.log10(_FUND_LO)) / (
                math.log10(_FUND_HI) - math.log10(_FUND_LO))
    return round(0.4 * t_score + 0.35 * z_score + 0.25 * f_score, 4)
