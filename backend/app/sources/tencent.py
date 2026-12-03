# backend/app/sources/tencent.py
"""腾讯批量行情（核心层）。不封 IP。字段索引实测校准自 a-stock-data skill §1.1。"""
import time
import urllib.request
from typing import Callable, Optional

_UA = {"User-Agent": "Mozilla/5.0"}
_CHUNK = 60


def _default_get(url: str) -> str:
    req = urllib.request.Request(url, headers=_UA)
    return urllib.request.urlopen(req, timeout=10).read().decode("gbk")


def _prefix(code: str) -> str:
    if code.startswith(("4", "8", "92")):
        return "bj" + code
    if code.startswith(("5", "6", "9")):
        return "sh" + code
    return "sz" + code


def parse_raw(text: str) -> dict:
    rows: dict = {}
    for line in text.strip().split(";"):
        if '"' not in line or "=" not in line:
            continue
        vals = line.split('"')[1].split("~")
        if len(vals) < 53:
            continue
        code = vals[2]
        # 量比哨兵：非空字符串 "0" 为真值但语义是缺失（竞价期无分钟分母）→ 视为 None 走估算
        vr = float(vals[49]) if vals[49] else None
        if vr is not None and vr <= 0:
            vr = None
        rows[code] = {
            "name": vals[1],
            "price": float(vals[3] or 0),
            "prev_close": float(vals[4] or 0),
            "open": float(vals[5] or 0),
            "change_pct": float(vals[32] or 0),
            "amount": float(vals[37] or 0) * 1e4,        # 万 → 元
            "vol_ratio": vr,
            "float_mcap": float(vals[44] or 0) or None,  # 亿
            "high": float(vals[33] or 0),
            "low": float(vals[34] or 0),
            "limit_up": float(vals[47]) if vals[47] else None,
        }
    return rows


def fetch_batch(codes: list[str], _get: Optional[Callable[[str], str]] = None) -> dict:
    _get = _get or _default_get
    out: dict = {}
    for i in range(0, len(codes), _CHUNK):
        url = "https://qt.gtimg.cn/q=" + ",".join(_prefix(c) for c in codes[i:i + _CHUNK])
        out.update(parse_raw(_get(url)))
        time.sleep(0.2)
    return out
