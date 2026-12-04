"""题材主线（同花顺涨停原因口径）。

题材 = 同花顺涨停揭秘 reason_type 按 '+' 拆分的标签（市场当天认的炒作逻辑）。
对交易日 D（全部只用 D-1 及之前信息，无未来函数）：
- 题材昨日涨停数 y_cnt[t]      = D-1 涨停股中带标签 t 的家数
- 题材持续天数 streak[t]        = 截止 D-1 连续"≥3 只涨停"的天数
- 个股题材集合                   = 该股在 D 之前窗口内所有涨停记录的标签并集（没涨停过 → 无题材）
- 个股所属主线                   = 其题材中 y_cnt 最大者
- 今日主线竞价高开 t_gap         = D 日该题材所有成员股的高开中位（9:25 可知）
输出 research/theme_ths_report.md
"""
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze_factors as af  # noqa: E402

NOISE = {"其他", "业绩增长", "预增", "年报增长", "三季报增长", "公告", "重组", "摘帽", "国企改革", "并购重组", "股权转让"}


def tags_of(r):
    raw = r.get("reason_type") or ""
    return {t.strip() for t in raw.replace("＋", "+").split("+") if t.strip() and t.strip() not in NOISE}


def main(eval_days=22):
    samples, all_dates, _ = af.build_samples()
    dates = all_dates[-eval_days:]
    ths = json.loads((af.DATA / "ths_limit.json").read_text())
    td = sorted(ths)
    tidx = {d: i for i, d in enumerate(td)}
    day_tags = {d: {r["code"]: tags_of(r) for r in v["info"]} for d, v in ths.items()}
    cnt = {d: defaultdict(int) for d in td}
    for d in td:
        for tg in day_tags[d].values():
            for t in tg:
                cnt[d][t] += 1

    def stock_themes(code, d):
        out = set()
        for dd in td:
            if dd >= d:
                break
            out |= day_tags[dd].get(code, set())
        return out

    def streak(t, i):
        k = 0
        for j in range(i - 1, -1, -1):
            if cnt[td[j]].get(t, 0) >= 3:
                k += 1
            else:
                break
        return k

    ev = [s for s in samples if s["date"] >= dates[0]]
    by_day = defaultdict(list)
    for s in ev:
        by_day[s["date"]].append(s)
    mkt = {d: (st.median(x["gap"] for x in v), st.median(x["ret_oc"] for x in v if not x["unbuyable"]))
           for d, v in by_day.items()}
    theme_cache = {}
    for d, v in by_day.items():
        members = defaultdict(list)
        for x in v:
            x["themes"] = stock_themes(x["code"], d)
            for t in x["themes"]:
                members[t].append(x["gap"])
        theme_cache[d] = {t: st.median(g) for t, g in members.items() if len(g) >= 3}

    cand = [s for s in ev if not s["unbuyable"] and 2 <= s["gap"] <= 6]
    for s in cand:
        d, i = s["date"], tidx.get(s["date"])
        y = td[i - 1] if i else None
        best = None
        for t in s["themes"]:
            c = cnt[y].get(t, 0) if y else 0
            if best is None or c > best[1]:
                best = (t, c)
        s["t_name"], s["t_cnt"] = best if best else (None, 0)
        s["t_streak"] = streak(s["t_name"], i) if best and i else 0
        s["t_gap"] = theme_cache[d].get(s["t_name"]) if best else None
        s["ex_oc"] = s["ret_oc"] - mkt[d][1]
        s["mkt_gap"] = mkt[d][0]

    H = ("| 分组 | 样本 | 覆盖天数 | 胜率(收盘) | 均值(收盘) | 跑赢大盘率 | 超额均值 | 胜率(次开) | 收绿率 |\n"
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|")

    def line(label, rows):
        if len(rows) < 5:
            return f"| {label} | {len(rows)} | 样本过少 | | | | | | |"
        n = len(rows)
        n1 = [r["ret_n1o"] for r in rows if r["ret_n1o"] is not None]
        return (f"| {label} | {n} | {len({r['date'] for r in rows})} | "
                f"{sum(r['ret_oc'] > 0 for r in rows) / n * 100:.1f}% | {st.mean(r['ret_oc'] for r in rows):.2f} | "
                f"{sum(r['ex_oc'] > 0 for r in rows) / n * 100:.1f}% | {st.mean(r['ex_oc'] for r in rows):.2f} | "
                f"{sum(x > 0 for x in n1) / max(len(n1), 1) * 100:.1f}% | "
                f"{sum(r['ret_oc'] < 0 for r in rows) / n * 100:.1f}% |")

    def tbl(title, groups, note=""):
        return "\n".join([f"\n### {title}\n"] + ([note, ""] if note else []) + [H] + [line(k, v) for k, v in groups])

    calm = [s for s in cand if s["mkt_gap"] < 0.8]
    rep = [f"# 题材主线研究 · 同花顺涨停原因口径（{dates[0]} ~ {dates[-1]}）\n",
           "候选 = 可买、高开 2~6%。个股题材来自其**此前**涨停记录的同花顺涨停原因；从没涨停过的记为\"无题材\"。",
           "主线强度 = 所属题材**昨日**涨停家数。全部 9:25 前可知。超额 = 个股开→收 − 全市场中位。\n"]
    B = [(-1, 0, "无题材"), (0, 1, "有题材·昨日0只"), (1, 3, "1~2只"), (3, 6, "3~5只"), (6, 999, "≥6只")]
    pick = lambda rows, a, b: [s for s in rows if (s["t_name"] is None if a < 0 else (s["t_name"] and a <= s["t_cnt"] < b))]
    rep.append(tbl("1. 所属题材昨日涨停家数", [(lab, pick(cand, a, b)) for a, b, lab in B]))
    rep.append(tbl("1b. 同上，剔除大盘普涨日（全市场高开中位≥0.8%）", [(lab, pick(calm, a, b)) for a, b, lab in B]))
    rep.append(tbl("2. 题材持续性（连续≥3只涨停天数）",
                   [(f"{k}天", [s for s in cand if s["t_name"] and s["t_streak"] == k]) for k in range(0, 3)]
                   + [("3天+", [s for s in cand if s["t_name"] and s["t_streak"] >= 3])]))
    main_ = [s for s in cand if s["t_cnt"] >= 3]
    rep.append(tbl("3. 主线(昨日≥3只涨停) × 今日该题材竞价集体高开(9:25)",
                   [("主线 · 题材今日高开中位<1%", [s for s in main_ if s["t_gap"] is not None and s["t_gap"] < 1]),
                    ("主线 · 1~2%", [s for s in main_ if s["t_gap"] is not None and 1 <= s["t_gap"] < 2]),
                    ("主线 · ≥2%", [s for s in main_ if s["t_gap"] is not None and s["t_gap"] >= 2]),
                    ("主线 · 剔除大盘普涨日", [s for s in main_ if s["mkt_gap"] < 0.8]),
                    ("主线 · 仅大盘普涨日", [s for s in main_ if s["mkt_gap"] >= 0.8])]))
    rep.append(tbl("4. 主线 × 个股位置",
                   [("主线 + 昨涨停", [s for s in main_ if s["lb"] >= 1]),
                    ("主线 + 非昨涨停 + MA20上方", [s for s in main_ if s["lb"] == 0 and (s["ma20r"] or -9) >= 0]),
                    ("主线 + 非昨涨停 + MA20下方", [s for s in main_ if s["lb"] == 0 and (s["ma20r"] or -9) < 0]),
                    ("非主线 + 昨涨停", [s for s in cand if s["t_cnt"] < 3 and s["lb"] >= 1]),
                    ("非主线 + 非昨涨停", [s for s in cand if s["t_cnt"] < 3 and s["lb"] == 0])]))
    rep.append("\n### 5. 每日主线（昨日涨停最多的同花顺题材）\n\n| 日期 | 昨日主线(涨停数) |\n|---|---|")
    for d in dates:
        i = tidx.get(d)
        if not i:
            continue
        top = sorted(cnt[td[i - 1]].items(), key=lambda x: -x[1])[:4]
        rep.append(f"| {d} | " + "、".join(f"{t}({n})" for t, n in top) + " |")
    (af.ROOT / "theme_ths_report.md").write_text("\n".join(rep) + "\n")
    print("report ->", af.ROOT / "theme_ths_report.md")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 22)
