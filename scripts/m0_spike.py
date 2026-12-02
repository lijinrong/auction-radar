# scripts/m0_spike.py
"""M0 数据可行性 spike —— 竞价时段实测两层抓取 + 录 fixture。throwaway，不入 app/。
用法:
  python scripts/m0_spike.py record    # 任意时间：录 fixture + 测全市场扫描耗时
  python scripts/m0_spike.py auction   # 交易日 9:15-9:26 跑：验证竞价字段 + 每轮耗时
"""
import json
import random
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
FIX = Path(__file__).resolve().parents[1] / "backend" / "tests" / "fixtures"


def tencent_batch(codes):
    """qt.gtimg.cn 一次最多 ~60 只，分块。"""
    out, CH = {}, 60
    for i in range(0, len(codes), CH):
        chunk = codes[i:i + CH]
        prefixed = [("sh" if c.startswith(("6", "9")) and not c.startswith("92") else
                     "bj" if c.startswith(("4", "8", "92")) else "sz") + c for c in chunk]
        url = "https://qt.gtimg.cn/q=" + ",".join(prefixed)
        req = urllib.request.Request(url, headers=UA)
        text = urllib.request.urlopen(req, timeout=10).read().decode("gbk")
        for line in text.strip().split(";"):
            if '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) > 52:
                out[vals[2]] = vals   # vals[2] 是纯 6 位代码
        time.sleep(0.2)
    return out


def em_get(url, params):
    """东财限流：串行 ≥1s + 抖动（spike 也必须守规矩）。"""
    time.sleep(1.0 + random.uniform(0.1, 0.4))
    from urllib.parse import urlencode
    req = urllib.request.Request(url + "?" + urlencode(params), headers=UA)
    return urllib.request.urlopen(req, timeout=15).read()


def clist_sweep(record=False):
    """全市场分页扫描：pz=100，pn 递增直到取满 total。返回 (rows, 耗时s, 请求数)。"""
    url, rows, pn, total = "https://push2.eastmoney.com/api/qt/clist/get", [], 1, None
    t0 = time.time()
    n_req = 0
    while True:
        d = json.loads(em_get(url, {
            "pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f6",
            "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
            "fields": "f12,f13,f14,f2,f3,f5,f6,f8,f10,f18,f21"}))
        n_req += 1
        data = d.get("data") or {}
        total = total or data.get("total", 0)
        diff = data.get("diff") or []
        rows.extend(diff)
        if record and pn == 1:
            FIX.mkdir(parents=True, exist_ok=True)
            (FIX / "clist_page.json").write_text(json.dumps(d, ensure_ascii=False))
        if len(rows) >= total or not diff:
            break
        pn += 1
    return rows, time.time() - t0, n_req


def zt_pool(date_yyyymmdd, record=False):
    d = json.loads(em_get("https://push2ex.eastmoney.com/getTopicZTPool", {
        "ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
        "Pageindex": 0, "pagesize": 10000, "sort": "fbt:asc", "date": date_yyyymmdd}))
    pool = (d.get("data") or {}).get("pool") or []
    if record:
        (FIX / "ztpool.json").write_text(json.dumps(d, ensure_ascii=False))
    return pool


def show_auction_fields(codes):
    q = tencent_batch(codes)
    print(f"\n== 腾讯批量 {len(codes)} 只，字段抽样 ==")
    for c, v in list(q.items())[:8]:
        # [1]名称 [3]现价 [4]昨收 [5]今开 [32]涨跌幅 [37]成交额万 [38]换手 [44]流通市值亿 [49]量比
        print(f"{v[1]}({c}): 价={v[3]} 昨收={v[4]} 开={v[5]} 涨幅={v[32]} "
              f"额万={v[37]} 量比f49={v[49]} 流通亿={v[44]}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "record"
    if mode == "record":
        FIX.mkdir(parents=True, exist_ok=True)
        sample = ["600519", "000001", "300750", "688017", "002463", "601318", "301111", "600000"]
        text = urllib.request.urlopen(
            urllib.request.Request(
                "https://qt.gtimg.cn/q=" + ",".join("sh" + c if c.startswith(("6", "9")) else "sz" + c
                                                    for c in sample), headers=UA),
            timeout=10).read().decode("gbk")
        (FIX / "tencent_sample.txt").write_text(text)
        pool = zt_pool(datetime.now().strftime("%Y%m%d"), record=True)
        rows, dur, n_req = clist_sweep(record=True)
        print(f"涨停池 {len(pool)} 只；全市场 {len(rows)} 行 / {n_req} 请求 / {dur:.1f}s")
        print(f"fixture 已写入 {FIX}")
    elif mode == "auction":
        # 交易日 9:15 起跑：每 15s 一轮腾讯批量 + 全市场扫描连续跑，观察字段随竞价演变
        codes = ["600519", "000001", "300750", "688017", "002463"]
        while datetime.now().strftime("%H%M") < "0926":
            ts = datetime.now().strftime("%H:%M:%S")
            show_auction_fields(codes)
            rows, dur, n_req = clist_sweep()
            top = sorted(rows, key=lambda r: -(r.get("f6") or 0))[:5]
            print(f"[{ts}] 扫描 {len(rows)} 行/{n_req} req/{dur:.1f}s 竞价额TOP5: "
                  + ", ".join(f"{r['f14']}({r['f12']}) f6={r['f6']} f10={r.get('f10')}" for r in top))
