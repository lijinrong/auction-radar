# backend/app/collector.py
"""两层数据合并 → QuoteRow → 评分 → LiveState。"""
import copy

from app.boards import board_of
from app.scoring import estimate_vol_ratio


def build_pool(preload: dict, watchlist: list | None) -> list:
    """核心池 = 预载中有 pool 标签的股票 + 自选，去重升序。"""
    codes = {c for c, v in preload.items() if v.get("pool")} | set(watchlist or [])
    return sorted(codes)


def merge_rows(core: dict, sweep: list, preload: dict) -> list:
    """核心层（刷新快）优先，发现层补全；量比优先级：core 字段 > sweep 同股字段 > 预载估算。"""
    sweep_vr = {s["code"]: s["vol_ratio"] for s in sweep if s.get("vol_ratio") is not None}
    rows: list = []
    seen: set = set()
    for code, q in core.items():
        prev = preload.get(code, {})
        vr, est = q.get("vol_ratio"), False
        if vr is None and code in sweep_vr:
            vr, est = sweep_vr[code], False             # 借用 sweep 真实字段
        if vr is None:
            vr = estimate_vol_ratio(q["amount"], prev.get("prev_amount"))
            est = vr is not None
        prev_close = q.get("prev_close") or prev.get("prev_close", 0.0)
        gap = q.get("change_pct") or ((q["price"] / prev_close - 1) * 100 if prev_close else 0.0)
        rows.append({"code": code, "name": q["name"], "board": board_of(code),
                     "price": q["price"], "prev_close": prev_close, "gap_pct": gap,
                     "amount": q["amount"], "vol_ratio": vr, "vol_ratio_est": est,
                     "float_mcap": q.get("float_mcap"), "pool": prev.get("pool")})
        seen.add(code)
    for s in sweep:
        c = s["code"]
        if c in seen:
            continue                                    # core 已覆盖
        vr, est = s["vol_ratio"], False
        if vr is None:
            vr = estimate_vol_ratio(s["amount"], preload.get(c, {}).get("prev_amount"))
            est = vr is not None
        rows.append({"code": c, "name": s["name"], "board": board_of(c),
                     "price": s["price"], "prev_close": s["prev_close"],
                     "gap_pct": s["gap_pct"], "amount": s["amount"],
                     "vol_ratio": vr, "vol_ratio_est": est,
                     "float_mcap": s.get("float_mcap"),
                     "pool": preload.get(c, {}).get("pool")})
    return rows


class LiveState:
    """最新一轮快照的内存态；snapshot 返回深拷贝（不可变对外）。"""

    def __init__(self) -> None:
        self._snap = {"round_no": 0, "ts": None, "rows": [], "board_stats": {},
                      "health": {}, "stale": False}

    def update(self, round_no: int, ts: str, ranked: list, stats: dict,
               health: dict, stale: bool) -> None:
        self._snap = {"round_no": round_no, "ts": ts, "rows": ranked,
                      "board_stats": stats, "health": health, "stale": stale}

    def snapshot(self) -> dict:
        return copy.deepcopy(self._snap)
