"""高开归因：大盘 / 板块(行业+概念) / 个股独立 / 趋势，对比各类型的后续表现。

输出 research/gap_types_report.md。依赖 analyze_factors.build_samples 与 research/data/sectors.json。
- mkt_gap   当日全市场高开中位数
- ind_gap   同申万二级行业高开中位数
- con_gap   所属概念（≥10 只成分）里高开中位数最高的那个概念的值 —— "最热题材"
- excess    个股高开 - 大盘中位
- 超额收益 ex_oc = 个股开→收 - 当日全市场开→收中位数（剔除大盘涨跌）
"""
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze_factors as af  # noqa: E402

ROOT = af.ROOT


def main(eval_days=22):
    samples, dates, _ = af.build_samples()
    dates = dates[-eval_days:]
    samples = [s for s in samples if s["date"] >= dates[0]]
    sec = json.loads((af.DATA / "sectors.json").read_text())
    ind, con = sec["industry"], sec["concepts"]

    by_day = defaultdict(list)
    for s in samples:
        by_day[s["date"]].append(s)
    day_info = {}
    for d, rows in by_day.items():
        gaps = defaultdict(list)
        cgaps = defaultdict(list)
        for s in rows:
            if s["code"] in ind:
                gaps[ind[s["code"]]].append(s["gap"])
            for c in con.get(s["code"], []):
                cgaps[c].append(s["gap"])
        ind_med = {k: st.median(v) for k, v in gaps.items() if len(v) >= 5}
        con_med = {k: st.median(v) for k, v in cgaps.items() if len(v) >= 10}
        mkt_gap = st.median(s["gap"] for s in rows)
        mkt_ret = st.median(s["ret_oc"] for s in rows if not s["unbuyable"])
        day_info[d] = {"mkt_gap": mkt_gap, "mkt_ret": mkt_ret,
                       "hot_con": sorted(con_med.items(), key=lambda x: -x[1])[:3]}
        for s in rows:
            s["mkt_gap"] = mkt_gap
            s["ind"] = ind.get(s["code"])
            s["ind_gap"] = ind_med.get(s["ind"])
            cs = [(c, con_med[c]) for c in con.get(s["code"], []) if c in con_med]
            s["con_name"], s["con_gap"] = max(cs, key=lambda x: x[1]) if cs else (None, None)
            s["excess"] = s["gap"] - mkt_gap
            s["ex_oc"] = s["ret_oc"] - mkt_ret

    buy = [s for s in samples if not s["unbuyable"]]

    def classify(s):
        sec_gap = max(x for x in (s["ind_gap"], s["con_gap"], -99) if x is not None)
        if s["mkt_gap"] >= 0.8:
            return "A 大盘普涨日"
        if sec_gap >= 1.5:
            return "B 板块/题材联动"
        return "C 个股独立高开"

    def trend(s):
        if s["lb"] >= 1:
            return "昨涨停"
        if s["ma20r"] is None:
            return "未知"
        if s["ma20r"] >= 3 and (s["prev5"] or 0) >= 0:
            return "上升趋势"
        if s["ma20r"] <= -3:
            return "下降趋势(超跌反弹)"
        return "震荡"

    cand = [s for s in buy if 2 <= s["gap"] <= 6]
    for s in cand:
        s["type"], s["trend"] = classify(s), trend(s)

    def line(label, rows):
        if not rows:
            return None
        n = len(rows)
        dm = defaultdict(list)
        for r in rows:
            dm[r["date"]].append(r["ex_oc"])
        n1 = [r["ret_n1o"] for r in rows if r["ret_n1o"] is not None]
        return (f"| {label} | {n} | {len(dm)} | {sum(r['ret_oc'] > 0 for r in rows) / n * 100:.1f}% | "
                f"{st.mean(r['ret_oc'] for r in rows):.2f} | "
                f"{sum(r['ex_oc'] > 0 for r in rows) / n * 100:.1f}% | {st.mean(r['ex_oc'] for r in rows):.2f} | "
                f"{st.mean(st.mean(v) for v in dm.values()):.2f} | "
                f"{sum(x > 0 for x in n1) / max(len(n1), 1) * 100:.1f}% | "
                f"{sum(r['ret_oc'] < 0 for r in rows) / n * 100:.1f}% |")

    H = ("| 分组 | 样本 | 覆盖天数 | 胜率(收盘) | 均值(收盘) | **跑赢大盘率** | **超额均值** | 超额日均 | 胜率(次开) | 收绿率 |\n"
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

    def tbl(title, groups, note=""):
        out = [f"\n### {title}\n", note, H] if note else [f"\n### {title}\n", H]
        out += [x for x in (line(k, v) for k, v in groups) if x]
        return "\n".join(out)

    rep = [f"# 高开归因研究（{dates[0]} ~ {dates[-1]}，{len(dates)} 个交易日）\n",
           "候选 = 可买、高开 2~6%（全板块）。**超额 = 个股开→收 − 当日全市场开→收中位数**，剔除大盘涨跌。",
           "分类：A 当日全市场高开中位数 ≥0.8%；否则 B 所属行业或最热概念高开中位数 ≥1.5%；否则 C 个股独立。\n"]

    rep.append("\n### 0. 每日大盘高开中位数 / 当日开→收中位数 / 最热概念\n")
    rep.append("| 日期 | 大盘高开中位 | 大盘开→收中位 | 候选数 | 最热概念(高开中位) |")
    rep.append("|---|---:|---:|---:|---|")
    cnt = defaultdict(int)
    for s in cand:
        cnt[s["date"]] += 1
    for d in dates:
        di = day_info[d]
        hc = "、".join(f"{c}({g:.1f})" for c, g in di["hot_con"])
        rep.append(f"| {d} | {di['mkt_gap']:.2f} | {di['mkt_ret']:.2f} | {cnt[d]} | {hc} |")

    types = sorted({s["type"] for s in cand})
    rep.append(tbl("1. 高开类型", [("全部候选", cand)] + [(t, [s for s in cand if s["type"] == t]) for t in types]))
    trends = ["昨涨停", "上升趋势", "震荡", "下降趋势(超跌反弹)"]
    rep.append(tbl("2. 趋势位置", [(t, [s for s in cand if s["trend"] == t]) for t in trends]))
    rep.append(tbl("3. 类型 × 趋势", [(f"{t} / {r}", [s for s in cand if s["type"] == t and s["trend"] == r])
                                    for t in types for r in trends]))
    rep.append(tbl("4. 超出大盘的高开幅度（excess）", af.bucket(cand, "excess", [-5, 1, 2, 3, 4, 5, 10])))
    rep.append(tbl("5. 个股高开 − 行业高开（个股独立强度）",
                   [(f"{lo}~{hi}", [s for s in cand if s["ind_gap"] is not None and lo <= s["gap"] - s["ind_gap"] < hi])
                    for lo, hi in [(-5, 1), (1, 2), (2, 3), (3, 4), (4, 10)]]))
    rep.append(tbl("6. 最热概念高开中位（题材热度）", af.bucket(cand, "con_gap", [-5, 0, 0.5, 1, 1.5, 2, 3, 10])))

    # 高开低走 → 次日：今日收绿的候选，次日表现
    nxt = [s for s in cand if s["ret_n1c"] is not None]
    rep.append("\n### 7. 当日高开低走收绿 vs 收红 → 次日（次日收盘相对今日开盘）\n")
    rep.append("| 当日走势 | 样本 | 次日收盘>今日开盘 比例 | 均值 |")
    rep.append("|---|---:|---:|---:|")
    for lab, f in [("收红(高开高走/守住)", lambda s: s["ret_oc"] > 0), ("收绿(高开低走)", lambda s: s["ret_oc"] <= 0)]:
        g = [s for s in nxt if f(s)]
        rep.append(f"| {lab} | {len(g)} | {sum(s['ret_n1c'] > 0 for s in g) / len(g) * 100:.1f}% | "
                   f"{st.mean(s['ret_n1c'] for s in g):.2f} |")

    (ROOT / "gap_types_report.md").write_text("\n".join(rep) + "\n")
    print("report ->", ROOT / "gap_types_report.md")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 22)
