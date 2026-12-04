# backend/app/sources/ths.py
"""同花顺两个零鉴权端点：当日强势股名单(+题材)、涨停揭秘(题材/板型/封单)。

spike 实测（2026-12-03）：强势股接口只返回 名单+题材（涨幅/成交额字段已下线），
涨停揭秘支持历史日期。transport 契约：`(url, params) -> 已解析 JSON dict`。
"""
import json
import urllib.request
from datetime import datetime
from typing import Callable, Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

CN = ZoneInfo("Asia/Shanghai")
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0 Safari/537.36"}
_LIMIT_FIELDS = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
                "1968584,3475914,9003,9004")


def _default_transport(url: str, params: dict) -> dict:
    sep = "&" if "?" in url else "?"                 # 基础 URL 已带 query 时用 & 拼接
    full = f"{url}{sep}{urlencode(params)}" if params else url
    req = urllib.request.Request(full, headers=_UA)
    return json.loads(urllib.request.urlopen(req, timeout=15).read())


def ths_hot(date_iso: Optional[str] = None,
            _transport: Optional[Callable] = None) -> list:
    """同花顺当日强势股名单：[{code, name, reason}]。零鉴权，无行情字段。"""
    date = date_iso or datetime.now(CN).date().isoformat()
    url = (f"http://zx.10jqka.com.cn/event/api/getharden/date/{date}/"
           f"orderby/date/orderway/desc/charset/GBK/")
    d = (_transport or _default_transport)(url, {})
    data = d.get("data") if isinstance(d, dict) else None
    if not isinstance(data, list):
        raise RuntimeError(f"同花顺强势股返回结构异常: {str(d)[:120]}")
    out = []
    for r in data:
        code = str(r.get("code") or "")
        if len(code) == 6 and code.isdigit():
            out.append({"code": code, "name": r.get("name") or "",
                        "reason": r.get("reason") or None})
    return out


def ths_limit_reason(date_yyyymmdd: str,
                     _transport: Optional[Callable] = None) -> dict:
    """同花顺涨停揭秘 → {code: {"reason","board_type","seal_amount"}}（自动翻页，单页 200）。"""
    url = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
           f"?field={_LIMIT_FIELDS}&filter=HS,GEM2STAR&order_field=330324&"
           "order_type=0&limit=200")
    out, page = {}, 1
    while True:
        d = (_transport or _default_transport)(url, {"date": date_yyyymmdd, "page": page})
        data = d.get("data") if isinstance(d, dict) else None
        info = (data or {}).get("info")
        if not isinstance(info, list):
            raise RuntimeError(f"同花顺涨停揭秘返回结构异常: {str(d)[:120]}")
        for r in info:
            code = str(r.get("code") or "")
            if len(code) == 6 and code.isdigit():
                out[code] = {"reason": r.get("reason_type") or None,
                             "board_type": r.get("limit_up_type") or None,
                             "seal_amount": float(r.get("order_amount") or 0)}
        pages = ((data or {}).get("page") or {}).get("count") or 1
        if page >= pages or page >= 5:
            return out
        page += 1
