# backend/app/sources/eastmoney.py
"""东财 push2(clist 全市场) + push2ex(涨停池)，经 em_get 串行限流；深交所交易日历。

限流铁律（a-stock-data skill 实测）：东财串行、间隔 ≥1s+抖动、禁并发。
M0 实测本网络 push2 有连接级重置 → clist_sweep 支持 hosts 回退，但**实时轮次只用
push2**（push2delay 延迟约 15 分钟，竞价时段拿到的是盘前数据，不可用于实时发现层）。
"""
import json
import random
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from app import paths
from typing import Callable, Optional
from urllib.parse import urlencode

_last_call = [0.0]
EM_MIN_INTERVAL = 1.0
_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}


def _transport(url: str, params: dict) -> dict:
    req = urllib.request.Request(url + "?" + urlencode(params), headers=_UA)
    return json.loads(urllib.request.urlopen(req, timeout=15).read())


def em_get(url: str, params: dict,
           _transport: Optional[Callable[[str, dict], dict]] = None) -> dict:
    _t = _transport or globals()["_transport"]
    wait = EM_MIN_INTERVAL - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait + random.uniform(0.1, 0.4))
    try:
        return _t(url, params)
    finally:
        _last_call[0] = time.time()


_CLIST_PATH = "/api/qt/clist/get"
_FS_ALL_A = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"      # 深主板+创业板+沪主板+科创板，不含北交所
_FIELDS = "f12,f13,f14,f2,f3,f6,f10,f18,f21"
_CLIST_HOSTS = ("push2.eastmoney.com",)              # 实时轮次只用 push2（见模块 docstring）


def _num(v) -> Optional[float]:
    if v in ("-", None, ""):
        return None
    return float(v)


def clist_sweep(_transport: Optional[Callable] = None,
                hosts: tuple = _CLIST_HOSTS) -> list:
    """全市场快照分页扫描。rows: {code,name,price,prev_close,gap_pct,amount(元),vol_ratio,float_mcap(亿)}。"""
    last_err: Exception | None = None
    for host in hosts:
        try:
            return _sweep_host(f"https://{host}{_CLIST_PATH}", _transport)
        except Exception as e:                        # noqa: BLE001 — 回退到下一个域名
            last_err = e
    raise RuntimeError(f"clist 全部域名失败: {last_err}")


def _sweep_host(url: str, _transport: Optional[Callable]) -> list:
    rows: list = []
    pn, total = 1, None
    while True:
        d = em_get(url, {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                         "fid": "f6", "fs": _FS_ALL_A, "fields": _FIELDS}, _transport=_transport)
        data = d.get("data") or {}
        total = total or data.get("total", 0)
        diff = data.get("diff") or []
        for it in diff:
            code = it.get("f12")
            if not code or not str(code).isdigit() or len(str(code)) != 6:
                continue                        # 畸形行不拖垮整轮
            price, prev = _num(it.get("f2")), _num(it.get("f18"))
            gap = (price / prev - 1) * 100 if price and prev else (_num(it.get("f3")) or 0.0)
            rows.append({"code": str(code), "name": it.get("f14") or "",
                         "price": price or 0.0, "prev_close": prev or 0.0,
                         "gap_pct": round(gap, 2),
                         "amount": _num(it.get("f6")) or 0.0,
                         "vol_ratio": _num(it.get("f10")),
                         "float_mcap": _num(it.get("f21"))})
        if not diff or len(rows) >= total:
            break
        pn += 1
    if not rows:
        # data:null / total=0 / 空 diff —— 东财限流的常见形态，按失败处理而非空结果
        raise RuntimeError(f"clist 返回空（total={total}），按失败处理")
    return rows


def parse_zt_pool(pool: list) -> dict:
    """涨停池原始行 → {code: "first_board" | "lianban-N"}；lbc 畸形按首板处理。"""
    out: dict = {}
    for p in pool:
        code = p.get("c")
        if not code:
            continue
        try:
            lbc = int(p.get("lbc") or 0)
        except (TypeError, ValueError):
            lbc = 0
        out[code] = "first_board" if lbc <= 1 else f"lianban-{lbc}"
    return out


def zt_pool_detail(date_yyyymmdd: str,
                   _transport: Optional[Callable] = None) -> dict:
    """涨停池明细：{code: {"pool","lbc","fund"(封板资金元),"zbc"(炸板次数),"fbt"(首封HHMMSS)}}。"""
    d = em_get("https://push2ex.eastmoney.com/getTopicZTPool",
               {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                "Pageindex": 0, "pagesize": 10000, "sort": "fbt:asc", "date": date_yyyymmdd},
               _transport=_transport)
    out: dict = {}
    for p in (d.get("data") or {}).get("pool") or []:
        code = p.get("c")
        if not code:
            continue
        try:
            lbc = int(p.get("lbc") or 0)
        except (TypeError, ValueError):
            lbc = 0
        fund, zbc, fbt = p.get("fund"), p.get("zbc"), p.get("fbt")
        out[code] = {
            "pool": "first_board" if lbc <= 1 else f"lianban-{lbc}",
            "lbc": lbc,
            "fund": float(fund) if isinstance(fund, (int, float)) else None,
            "zbc": int(zbc) if isinstance(zbc, (int, float)) else None,
            "fbt": int(fbt) if isinstance(fbt, (int, float)) else None,
        }
    return out


def zt_pool(date_yyyymmdd: str,
            _transport: Optional[Callable] = None) -> dict:
    """兼容映射：{code: pool 标签}。"""
    return {c: v["pool"] for c, v in zt_pool_detail(date_yyyymmdd, _transport=_transport).items()}


def em_zb_pool(date_yyyymmdd: str,
               _transport: Optional[Callable] = None) -> int:
    """炸板池数量（情绪温度计用，push2ex 子域）。"""
    d = em_get("https://push2ex.eastmoney.com/getTopicZBPool",
               {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                "Pageindex": 0, "pagesize": 10000, "sort": "fbt:asc", "date": date_yyyymmdd},
               _transport=_transport)
    return len((d.get("data") or {}).get("pool") or [])


def market_sentiment(date_yyyymmdd: str,
                     _transport: Optional[Callable] = None):
    """打板情绪：炸板率/最高板/连板梯队。任一接口失败返回 None（不阻塞预载）。"""
    try:
        detail = zt_pool_detail(date_yyyymmdd, _transport=_transport)
        zb = em_zb_pool(date_yyyymmdd, _transport=_transport)
    except Exception:                                    # noqa: BLE001
        return None
    zt = len(detail)
    if zt + zb == 0:
        return None
    ladder: dict = {}
    for v in detail.values():
        ladder[str(v["lbc"])] = ladder.get(str(v["lbc"]), 0) + 1
    return {"break_rate": round(zb / (zt + zb) * 100, 1),
            "max_height": max((v["lbc"] for v in detail.values()), default=0),
            "ladder": dict(sorted(ladder.items(), key=lambda kv: int(kv[0]))),
            "zt_count": zt, "zb_count": zb}


# ── 深交所交易日历（a-stock-data skill §12.4）────────────────────────
def _calendar_cache() -> Path:
    data_dir = paths.data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "calendar_cache.json"


def _month_days(year: int, month: int) -> set:
    key = f"{year}-{month:02d}"
    cache_path = _calendar_cache()
    cache: dict = {}
    if cache_path.exists():
        try:
            loaded = json.loads(cache_path.read_text())
            if isinstance(loaded, dict):
                cache = loaded
        except (ValueError, OSError):
            cache = {}                # 缓存损坏（非原子写的残file）→ 重新拉取
    if key in cache:
        return set(cache[key])
    d = _transport("https://www.szse.cn/api/report/exchange/onepersistenthour/monthList",
                   {"month": key})
    days = {r["jyrq"] for r in d.get("data", []) if r.get("jybz") == "1"}
    if not days:
        raise RuntimeError(f"深交所日历 {key} 返回空，接口可能变化")
    cache[key] = sorted(days)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache))
    tmp.replace(cache_path)           # 原子写，避免断电留下半个 JSON
    return days


def is_trading_day(d: date) -> bool:
    return d.isoformat() in _month_days(d.year, d.month)


def prev_trading_day(d: date) -> date:
    d = d - timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d
