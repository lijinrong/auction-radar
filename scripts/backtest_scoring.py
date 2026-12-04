"""用生产评分代码回测：旧版(一期) vs 新版(三期) 在同一段历史上的表现。

历史拿不到竞价金额/量比 → 两版都给中性值（金额 1 亿、量比 10，均能过硬过滤），
其余字段（高开/昨涨停/昨额/MA20/近5日/题材主线/大盘基准）与实盘口径一致，
趋势与主线直接调用 app.factors（与预载同一套代码）。
用法：python3 scripts/backtest_scoring.py [旧版 scoring.py 路径] [天数]
"""
import importlib.util
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_factors as af  # noqa: E402
from app.config import DEFAULT_PARAMS, LEGACY_GAP_RANGES, LEGACY_WEIGHTS  # noqa: E402
from app.factors import theme_features, trend_features, market_gap  # noqa: E402
from app import scoring as new_scoring  # noqa: E402

AUCTION_AMOUNT, VOL_RATIO = 1e8, 10.0


def load_old(path):
    spec = importlib.util.spec_from_file_location("old_scoring", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main(old_path, eval_days=22):
    old = load_old(old_path)
    old_params = {**DEFAULT_PARAMS, "weights": dict(LEGACY_WEIGHTS), "gap_ranges": dict(LEGACY_GAP_RANGES)}
    samples, all_dates, _ = af.build_samples()
    dates = all_dates[-eval_days:]
    kl = json.loads((af.DATA / "klines.json").read_text())
    ths = json.loads((af.DATA / "ths_limit.json").read_text())
    kdates = sorted({r[0] for rows in kl.values() for r in rows if r[0] >= all_dates[0]})
    closes = {d: {} for d in kdates}
    for code, rows in kl.items():
        for r in rows:
            if r[0] in closes and r[2]:
                closes[r[0]][code] = r[2]
    ths_days = {d: {x["code"]: x.get("reason_type") for x in v["info"]} for d, v in ths.items()}
    tdates = sorted(ths_days)

    by_day = defaultdict(list)
    for s in samples:
        if s["date"] >= dates[0]:
            by_day[s["date"]].append(s)
    res = {"old": defaultdict(list), "new": defaultdict(list)}
    for d in dates:
        i = kdates.index(d)
        trend = trend_features([closes[x] for x in kdates[max(0, i - 20):i]])
        ti = tdates.index(d) if d in tdates else len(tdates)
        theme = theme_features([ths_days[x] for x in tdates[max(0, ti - 20):ti]])
        rows_all = by_day[d]
        mg = market_gap({s["code"]: {"change_pct": s["gap"], "amount": 1} for s in rows_all})
        rows = []
        for s in rows_all:
            if s["unbuyable"]:
                continue
            pool = None if s["lb"] == 0 else ("first_board" if s["lb"] == 1 else f"lianban-{s['lb']}")
            rows.append({"code": s["code"], "name": s["name"], "board": s["board"],
                         "gap_pct": s["gap"], "amount": AUCTION_AMOUNT, "vol_ratio": VOL_RATIO,
                         "pool": pool, "prev_amount": s["y_amt"],
                         **(trend.get(s["code"]) or {}), **(theme.get(s["code"]) or {}),
                         "_s": s})
        mkt_ret = st.median(s["ret_oc"] for s in rows_all if not s["unbuyable"])
        for name, ranked in (("old", old.rank(rows, old_params)),
                             ("new", new_scoring.rank(rows, DEFAULT_PARAMS, mg))):
            for k, r in enumerate(ranked):
                s = r["_s"]
                res[name][d].append({"rank": k, "ret_oc": s["ret_oc"], "ex": s["ret_oc"] - mkt_ret,
                                     "n1o": s["ret_n1o"], "n1c": s["ret_n1c"]})

    def summ(name, topn):
        picks = [x for d in dates for x in res[name][d] if topn is None or x["rank"] < topn]
        if not picks:
            return f"| {name} | 0 | | | | | | |"
        days = [d for d in dates if any(topn is None or x["rank"] < topn for x in res[name][d])]
        dm = [st.mean(x["ret_oc"] for x in res[name][d] if topn is None or x["rank"] < topn) for d in days]
        n1 = [x["n1o"] for x in picks if x["n1o"] is not None]
        return (f"| {name} | {len(picks)} ({len(picks) / len(dates):.1f}/日) | {len(days)}/{len(dates)} | "
                f"{sum(x['ret_oc'] > 0 for x in picks) / len(picks) * 100:.1f}% | "
                f"{sum(x['ex'] > 0 for x in picks) / len(picks) * 100:.1f}% | "
                f"{st.mean(dm):.2f} | {sum(v > 0 for v in dm)}/{len(dm)} | "
                f"{sum(v > 0 for v in n1) / max(len(n1), 1) * 100:.1f}% |")

    out = [f"# 评分回测：一期 vs 三期（{dates[0]} ~ {dates[-1]}，{len(dates)} 个交易日）\n",
           "竞价金额/量比历史不可得，两版都给中性值；其余字段与实盘一致。收益：开盘买入。",
           "日等权均值 = 每天入选股票等权平均后再对天数平均（与系统结算口径一致）。\n"]
    for topn in (5, 10, 20, None):
        out.append(f"\n### {'全部入榜' if topn is None else f'每日前 {topn}'}\n")
        out.append("| 版本 | 入选数 | 有票天数 | 胜率(收盘) | 跑赢大盘率 | 日等权均值 | 正收益天数 | 胜率(次开) |")
        out.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        out += [summ("old", topn), summ("new", topn)]
    out.append("\n### 逐日：前 10 日等权（开→收）\n\n| 日期 | 一期 | 三期 | 三期入榜数 |\n|---|---:|---:|---:|")
    for d in dates:
        f = lambda n: (f"{st.mean(x['ret_oc'] for x in res[n][d] if x['rank'] < 10):.2f}"
                       if res[n][d] else "空仓")
        out.append(f"| {d} | {f('old')} | {f('new')} | {len(res['new'][d])} |")
    (af.ROOT / "backtest_report.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 22)
