"""本地演示：用真实数据回放某交易日竞价 → 定版 → 结算，写入本地库供页面查看。

- 预载：调用生产 Scheduler._do_preload（真实通达信盘后包/涨停池/同花顺/20 日历史）
- 竞价：用当日真实开盘价作为竞价撮合价（research/data/klines.json）；
  竞价金额/量比历史不可得 → 给中性值（金额 1 亿、量比 10），页面上这两列不代表真实竞价
- 结算：腾讯当日收盘行情（需在当日收盘后运行）
用法：cd backend && ../.venv/bin/python ../scripts/replay_day.py 2026-12-03
"""
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import logging  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

from app import paths, scheduler as sch  # noqa: E402
from app.collector import LiveState, merge_rows  # noqa: E402
from app.factors import market_gap  # noqa: E402
from app.scoring import rank  # noqa: E402
from app.settle import settle_rows  # noqa: E402
from app.sources.tencent import fetch_batch  # noqa: E402
from app.storage import Store  # noqa: E402

CN = ZoneInfo("Asia/Shanghai")


def main(day: str):
    y, m, d = map(int, day.split("-"))
    store = Store(str(paths.data_dir() / "auction.db"))
    store.init_schema()
    s = sch.Scheduler(store, LiveState())
    sch._now = lambda: datetime(y, m, d, 9, 15, tzinfo=CN)
    s._warm_history(900)          # 模拟盘后补齐（首次部署的预载窗口内补不全）
    s._do_preload()
    if s._preload_degraded or not s.preload:
        raise SystemExit("预载失败")
    pre = s.preload
    n_trend = sum(1 for v in pre.values() if v.get("ma20r") is not None)
    n_theme = sum(1 for v in pre.values() if v.get("theme"))
    print(f"预载 {len(pre)} 只：有趋势 {n_trend}，有题材 {n_theme}，样本 {len(s.market_sample)}")

    kl = json.loads((ROOT / "research/data/klines.json").read_text())
    uni = json.loads((ROOT / "research/data/universe.json").read_text())
    sweep, gaps = [], {}
    for code, rows in kl.items():
        r = next((x for x in rows if x[0] == day), None)
        if not r or code not in pre:
            continue
        prev = pre[code]["prev_close"]
        o = r[1]
        gap = (o / prev - 1) * 100
        gaps[code] = {"change_pct": gap, "amount": 1}
        sweep.append({"code": code, "name": (uni.get(code) or {}).get("name", ""), "price": o,
                      "prev_close": prev, "gap_pct": round(gap, 2), "amount": 1e8,
                      "vol_ratio": 10.0, "float_mcap": (uni.get(code) or {}).get("float_mcap")})
    mg = market_gap({c: gaps[c] for c in s.market_sample if c in gaps})
    params = store.get_settings()
    ranked = rank(merge_rows({}, sweep, pre), params, mg)
    market = ({"gap": mg, "rally": mg >= params["rally_threshold"], "threshold": params["rally_threshold"]}
              if mg is not None else None)
    store.save_final(day, "09:25:30", ranked, {**params, "market": market})
    print(f"大盘样本竞价高开中位 {mg}%（普涨日阈值 {params['rally_threshold']}%）；定版 {len(ranked)} 只")
    for r in ranked[:10]:
        print(f"  {r['score']:5.1f} {r['code']} {r['name']:<6} 高开{r['gap_pct']:5.2f}% "
              f"主线={r.get('theme')}({r.get('theme_cnt')}) 池={r.get('pool')} MA20={r.get('ma20r')}")

    if day == datetime.now(CN).date().isoformat():
        quotes = fetch_batch([r["code"] for r in ranked])
    else:                         # 历史日：用当日日 K 结算
        quotes = {}
        for r in ranked:
            k = next((x for x in kl.get(r["code"], []) if x[0] == day), None)
            if k:
                pct = 0.2 if r["board"] in ("chinext", "star") else 0.1
                lu = int(r["prev_close"] * (1 + pct) * 100 + 0.5) / 100
                quotes[r["code"]] = {"name": r["name"], "open": k[1], "price": k[2],
                                     "high": k[3], "low": k[4], "limit_up": lu}
    out = settle_rows(ranked, quotes)
    store.save_settle(day, "15:05:00", out)
    print("结算:", {k: v for k, v in out["summary"].items() if k != "skipped"})


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2026-12-03")
