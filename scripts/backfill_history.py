"""回补近一个多月的历史数据，供因子研究用（离线脚本，不进服务）。

产出（research/data/）：
- universe.json   全 A 股（沪深主板/创业板/科创板）代码→{name, float_mcap(亿)}，来自腾讯批量行情
- klines.json     代码→[[date, open, close, high, low, vol, amount, chg_pct, chg_amt], ...]（东财 push2his，不复权）
- ths_limit.json  日期→同花顺涨停揭秘原始 info 列表 + limit_up_count（封板时间/炸板次数/封单/题材）

不复权 + 涨跌额：prev_close = close - chg_amt，除权日也是真实昨收，涨停价可准确计算。
用法：python3 scripts/backfill_history.py [--days 45]
"""
import argparse
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlencode

OUT = Path(__file__).resolve().parent.parent / "research" / "data"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0 Safari/537.36"}


def get(url: str, encoding: str = "utf-8", retries: int = 3) -> str:
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return urllib.request.urlopen(req, timeout=15).read().decode(encoding, "ignore")
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(1.5 * (i + 1))
    return ""


def candidate_codes() -> list:
    rngs = [("sh", 600000, 606000), ("sh", 688000, 690000),
            ("sz", 1, 4000), ("sz", 300000, 302000)]
    return [f"{p}{n:06d}" for p, a, b in rngs for n in range(a, b)]


def fetch_universe() -> dict:
    codes = candidate_codes()
    batches = [codes[i:i + 80] for i in range(0, len(codes), 80)]
    uni: dict = {}

    def one(batch):
        text = get("https://qt.gtimg.cn/q=" + ",".join(batch), "gbk")
        out = {}
        for line in text.split(";"):
            if '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) < 50 or not vals[2]:
                continue
            out[vals[2]] = {"name": vals[1], "float_mcap": float(vals[44] or 0) or None,
                            "price": float(vals[3] or 0)}
        return out

    with ThreadPoolExecutor(6) as ex:
        for f in as_completed([ex.submit(one, b) for b in batches]):
            uni.update(f.result())
    # 去掉无报价（未上市/退市）
    return {c: v for c, v in uni.items() if v["price"] > 0 or v["float_mcap"]}


def _to_rows(raw: list) -> list:
    """raw: [(date, o, c, h, l, amount)] → 统一行格式，昨收取前一根收盘。"""
    rows, prev_c = [], None
    for date, o, c, h, l, amt in raw:
        if prev_c:
            rows.append([date, o, c, h, l, None, amt,
                         (c / prev_c - 1) * 100, round(c - prev_c, 4)])
        prev_c = c
    return rows


def _kline_tx(code: str, lmt: int) -> list:
    """腾讯前复权日 K（proxy 域名）。前复权序列内部一致，除权日无假缺口。
    成交额按 量×均价 估算（科创板量单位为股，其余为手）。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    d = json.loads(get("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?"
                       f"param={sym},day,,,{lmt + 1},qfq", retries=1))
    node = (d.get("data") or {}).get(sym) or {}
    raw = node.get("qfqday") or node.get("day") or []
    mult = 1 if code.startswith("68") else 100
    out = []
    for k in raw:
        o, c, h, l, v = (float(x) for x in k[1:6])
        out.append((k[0], o, c, h, l, v * mult * (o + c) / 2))
    return _to_rows(out)


def _kline_sina(code: str, lmt: int) -> list:
    """新浪不复权日 K（量单位为股）。除权日会有假缺口，影响极少数样本。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    d = json.loads(get("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                       f"CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={lmt + 1}",
                       retries=1) or "[]")
    out = []
    for k in d or []:
        o, c, h, l, v = (float(k[x]) for x in ("open", "close", "high", "low", "volume"))
        out.append((k["day"], o, c, h, l, v * (o + c) / 2))
    return _to_rows(out)


_SOURCES = [_kline_tx, _kline_sina]
_cool = {f.__name__: 0.0 for f in _SOURCES}


def fetch_kline(code: str, lmt: int) -> list:
    """按代码轮换数据源；某源失败冷却 60s，期间走另一个源。"""
    order = _SOURCES if int(code) % 2 == 0 else _SOURCES[::-1]
    last = None
    for f in order:
        if _cool[f.__name__] > time.time():
            continue
        try:
            rows = f(code, lmt)
            time.sleep(0.25)
            return rows
        except Exception as e:
            last = e
            _cool[f.__name__] = time.time() + 60
    raise RuntimeError(f"all sources failed/cooling: {last!r}")


def fetch_klines(codes: list, lmt: int) -> dict:
    """逐股缓存到 research/data/kl/，可断点续跑；失败的多轮重试。"""
    cache = OUT / "kl"
    cache.mkdir(exist_ok=True)
    for rnd in range(4):
        todo = [c for c in codes if not (cache / f"{c}.json").exists()]
        if not todo:
            break
        print(f"  round {rnd}: {len(todo)} to fetch", flush=True)
        fail = 0
        with ThreadPoolExecutor(3) as ex:
            futs = {ex.submit(fetch_kline, c, lmt): c for c in todo}
            for i, f in enumerate(as_completed(futs), 1):
                c = futs[f]
                try:
                    (cache / f"{c}.json").write_text(json.dumps(f.result()))
                except Exception:
                    fail += 1
                    time.sleep(0.5)
                if i % 500 == 0:
                    print(f"  klines {i}/{len(todo)} fail={fail}", flush=True)
        if fail:
            time.sleep(60)
    out = {c: json.loads((cache / f"{c}.json").read_text())
           for c in codes if (cache / f"{c}.json").exists()}
    print(f"  klines done: {len(out)} ok, {len(codes) - len(out)} missing", flush=True)
    return out


def fetch_ths_limit(date: str) -> dict:
    fields = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
              "1968584,3475914,9003,9004")
    info, page, meta = [], 1, {}
    while True:
        url = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?"
               + urlencode({"field": fields, "filter": "HS,GEM2STAR", "order_field": "330324",
                            "order_type": 0, "page": page, "limit": 200, "date": date}))
        d = json.loads(get(url)).get("data") or {}
        info += d.get("info") or []
        meta = {"limit_up_count": d.get("limit_up_count"), "limit_down_count": d.get("limit_down_count")}
        pg = d.get("page") or {}
        if page >= (pg.get("count") or 1):
            break
        page += 1
        time.sleep(0.5)
    for r in info:
        r.pop("time_preview", None)
    return {"info": info, **meta}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=45, help="每只股票拉取的日 K 根数")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    uf = OUT / "universe.json"
    if uf.exists():
        uni = json.loads(uf.read_text())
    else:
        uni = fetch_universe()
        uf.write_text(json.dumps(uni, ensure_ascii=False))
    print(f"universe: {len(uni)} stocks ({time.time() - t0:.0f}s)", flush=True)

    kl = fetch_klines(sorted(uni), args.days)
    (OUT / "klines.json").write_text(json.dumps(kl))
    print(f"klines saved ({time.time() - t0:.0f}s)", flush=True)

    from collections import Counter
    cnt = Counter(r[0] for rows in kl.values() for r in rows)
    dates = sorted(d for d, n in cnt.items() if n >= 1000)   # 剔除停牌/退市股的远古 K 线日期
    tf = OUT / "ths_limit.json"
    ths = json.loads(tf.read_text()) if tf.exists() else {}
    for d in dates:
        if d in ths and ths[d].get("info"):
            continue
        ymd = d.replace("-", "")
        try:
            ths[d] = fetch_ths_limit(ymd)
            print(f"  ths {d}: {len(ths[d]['info'])} limit-ups", flush=True)
        except Exception as e:
            print(f"  ths {d} failed: {e}", flush=True)
        time.sleep(0.5)
    (OUT / "ths_limit.json").write_text(json.dumps(ths, ensure_ascii=False))
    print(f"all done ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
