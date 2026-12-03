"""因子分桶研究：读 research/data/ 下的回补数据，输出 research/factor_report.md。

口径（与 settle.py 对齐并扩展）：
- 买入 = 当日开盘价（≈竞价匹配价）；一字板（开盘=涨停且全天未破）记为不可买，单列
- ret_oc  = 收盘/开盘-1（现系统口径，T+0 理论值）
- ret_oh  = 最高/开盘-1（盘中最大浮盈）
- ret_n1o = 次日开盘/今日开盘-1（T+1 最早可卖出点）
- ret_n1c = 次日收盘/今日开盘-1
- 历史回补拿不到竞价金额/竞价量比，这两维不在本研究内；用"昨日成交额"做流动性代理
"""
import json
import statistics as st
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent / "research"
DATA = ROOT / "data"
CN = ZoneInfo("Asia/Shanghai")
GAP_RANGES = {"sh_main": (2, 7), "sz_main": (2, 7), "chinext": (2, 12), "star": (2, 12)}


def board_of(code: str) -> str:
    if code.startswith("688") or code.startswith("689"):
        return "star"
    if code.startswith("6"):
        return "sh_main"
    if code.startswith("30"):
        return "chinext"
    return "sz_main"


def limit_price(prev: float, pct: float) -> float:
    return int(prev * (1 + pct) * 100 + 0.5 + 1e-6) / 100


def hhmmss(unix_s) -> int | None:
    try:
        t = datetime.fromtimestamp(int(unix_s), CN)
        return t.hour * 10000 + t.minute * 100 + t.second
    except (TypeError, ValueError):
        return None


def _ma_ratio(rows, i, n):
    """昨收相对 n 日均线的偏离 %（窗口截止昨日）。"""
    win = rows[i - n:i] if i >= n else None
    if not win or any(w is None for w in win):
        return None
    ma = sum(w["c"] for w in win) / n
    return (win[-1]["c"] / ma - 1) * 100


def build_samples():
    uni = json.loads((DATA / "universe.json").read_text())
    kl = json.loads((DATA / "klines.json").read_text())
    ths = json.loads((DATA / "ths_limit.json").read_text())
    ths_by_day = {d: {r["code"]: r for r in v["info"]} for d, v in ths.items()}

    # 每日市场情绪（用于"次日"决策：D 日用 D-1 的数据）
    senti = {}
    for d, v in ths.items():
        c = (v.get("limit_up_count") or {}).get("today") or {}
        num, hist = c.get("num") or 0, c.get("history_num") or 0
        ld = ((v.get("limit_down_count") or {}).get("today") or {}).get("num")
        senti[d] = {"zt": num, "zb": max(hist - num, 0),
                    "break_rate": (hist - num) / hist * 100 if hist else None, "dt": ld}

    samples = []
    zt_premium = defaultdict(list)   # D 日：昨日涨停股今日开盘→收盘
    for code, rows in kl.items():
        name = (uni.get(code) or {}).get("name", "")
        if "ST" in name.upper() or "退" in name:
            continue
        board = board_of(code)
        pct = 0.2 if board in ("chinext", "star") else 0.1
        st_rows = []
        for r in rows:
            date, o, c, h, l, vol, amt, chg_pct, chg_amt = r
            if not o or not c or chg_amt is None:
                st_rows.append(None)
                continue
            prev = round(c - chg_amt, 3)
            lu = limit_price(prev, pct)
            st_rows.append({"date": date, "o": o, "c": c, "h": h, "l": l, "amt": amt,
                            "prev": prev, "lu": lu,
                            "zt": c >= lu - 0.005, "touch": h >= lu - 0.005})
        for i in range(6, len(st_rows)):
            t, y = st_rows[i], st_rows[i - 1]
            if not t or not y or t["prev"] <= 0:
                continue
            # 连板数：截止昨日连续涨停天数
            lb = 0
            j = i - 1
            while j >= 0 and st_rows[j] and st_rows[j]["zt"]:
                lb += 1
                j -= 1
            gap = (t["o"] / t["prev"] - 1) * 100
            unbuyable = t["o"] >= t["lu"] - 0.005 and t["l"] >= t["lu"] - 0.005
            n1 = st_rows[i + 1] if i + 1 < len(st_rows) else None
            c5 = st_rows[i - 6]
            yinfo = ths_by_day.get(y["date"], {}).get(code) if y["zt"] else None
            s = {"code": code, "name": name, "date": t["date"], "board": board,
                 "gap": gap, "unbuyable": unbuyable,
                 "ret_oc": (t["c"] / t["o"] - 1) * 100,
                 "ret_oh": (t["h"] / t["o"] - 1) * 100,
                 "ret_n1o": (n1["o"] / t["o"] - 1) * 100 if n1 else None,
                 "ret_n1c": (n1["c"] / t["o"] - 1) * 100 if n1 else None,
                 "zt_close": t["zt"],
                 "lb": lb, "y_zb": (not y["zt"]) and y["touch"],
                 "prev5": (y["c"] / c5["c"] - 1) * 100 if c5 else None,
                 "ma20r": _ma_ratio(st_rows, i, 20),
                 "y_amt": y["amt"], "mcap": (uni.get(code) or {}).get("float_mcap"),
                 "room": (t["lu"] / t["o"] - 1) * 100,
                 "y_fbt": hhmmss(yinfo.get("first_limit_up_time")) if yinfo else None,
                 "y_open_num": (yinfo.get("open_num") or 0) if yinfo else None,
                 "y_seal": yinfo.get("order_amount") if yinfo else None,
                 "y_type": yinfo.get("limit_up_type") if yinfo else None}
            samples.append(s)
            if lb >= 1 and not unbuyable:
                zt_premium[t["date"]].append(s["ret_oc"])
    # 情绪因子挂到样本：D 日看 D-1 情绪 + D-1 的昨涨停溢价
    dates = sorted({s["date"] for s in samples})
    prev_of = {d: dates[k - 1] for k, d in enumerate(dates) if k > 0}
    for s in samples:
        pd_ = prev_of.get(s["date"])
        sv = senti.get(pd_) if pd_ else None
        s["y_break_rate"] = sv["break_rate"] if sv else None
        s["y_zt_num"] = sv["zt"] if sv else None
        prem = zt_premium.get(pd_) if pd_ else None
        s["y_zt_premium"] = st.mean(prem) if prem else None
    return samples, dates, senti


def stats(rows, key="ret_oc"):
    xs = [r[key] for r in rows if r.get(key) is not None]
    if not xs:
        return None
    return {"n": len(xs), "win": sum(1 for x in xs if x > 0) / len(xs) * 100,
            "mean": st.mean(xs), "med": st.median(xs)}


def table(title, groups, note=""):
    out = [f"\n### {title}\n"]
    if note:
        out.append(note + "\n")
    out.append("| 分组 | 样本 | 胜率(收盘) | 均值(收盘) | 中位(收盘) | 均值(最高) | 胜率(次开) | 均值(次开) | 均值(次收) | 封板率 |")
    out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for label, rows in groups:
        a = stats(rows, "ret_oc")
        if not a:
            continue
        b, c, d = stats(rows, "ret_oh"), stats(rows, "ret_n1o"), stats(rows, "ret_n1c")
        zt = sum(1 for r in rows if r["zt_close"]) / len(rows) * 100
        f = lambda x, k: f"{x[k]:.2f}" if x else "-"
        out.append(f"| {label} | {a['n']} | {a['win']:.1f}% | {a['mean']:.2f} | {a['med']:.2f} | "
                   f"{f(b, 'mean')} | {c['win']:.1f}% | {f(c, 'mean')} | {f(d, 'mean')} | {zt:.1f}% |"
                   if c else
                   f"| {label} | {a['n']} | {a['win']:.1f}% | {a['mean']:.2f} | {a['med']:.2f} | "
                   f"{f(b, 'mean')} | - | - | - | {zt:.1f}% |")
    return "\n".join(out)


def bucket(rows, key, edges, fmt="{lo}~{hi}"):
    groups = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        g = [r for r in rows if r.get(key) is not None and lo <= r[key] < hi]
        groups.append((fmt.format(lo=lo, hi=hi), g))
    return groups


def main():
    import sys
    eval_days = int(sys.argv[1]) if len(sys.argv) > 1 else 22   # 只统计最近 N 个交易日，更早的只作回看
    samples, dates, senti = build_samples()
    dates = dates[-eval_days:]
    samples = [s for s in samples if s["date"] >= dates[0]]
    buy = [s for s in samples if not s["unbuyable"]]
    main_b = [s for s in buy if s["board"] in ("sh_main", "sz_main")]
    gem_b = [s for s in buy if s["board"] in ("chinext", "star")]
    # 现系统硬过滤（去掉拿不到的金额/量比两项）
    cur = [s for s in buy if GAP_RANGES[s["board"]][0] <= s["gap"] <= GAP_RANGES[s["board"]][1]]
    rep = [f"# 竞价因子历史研究（{dates[0]} ~ {dates[-1]}，{len(dates)} 个交易日）\n",
           f"样本：{len(samples)} 股日（剔除 ST/退市；不可买一字板 {len(samples) - len(buy)} 个单列）。",
           "收益口径：开盘买入；收盘=当日收盘卖、最高=盘中最高、次开=次日开盘卖、次收=次日收盘卖。单位 %。",
           "**无竞价金额/量比**（历史拿不到），用昨日成交额代理流动性。\n"]

    rep.append(table("0. 基准：全市场 vs 现系统高开区间候选", [
        ("全市场(可买)", buy), ("现系统候选(高开区间内)", cur),
        ("主板 高开2~7%", [s for s in cur if s["board"] in ("sh_main", "sz_main")]),
        ("创/科 高开2~12%", [s for s in cur if s["board"] in ("chinext", "star")])]))

    rep.append(table("1a. 高开幅度 — 主板", bucket(main_b, "gap", [-3, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10.5])))
    rep.append(table("1b. 高开幅度 — 创业板/科创板", bucket(gem_b, "gap", [-3, 0, 2, 4, 6, 8, 10, 12, 15, 21])))
    rep.append(table("1c. 距涨停剩余空间（现系统候选）", bucket(cur, "room", [0, 2, 3, 4, 5, 6, 8, 10, 20]),
                     "room = 涨停价/开盘价-1。"))

    pool_groups = [("非昨涨停/炸板", [s for s in cur if s["lb"] == 0 and not s["y_zb"]]),
                   ("昨日炸板", [s for s in cur if s["y_zb"]]),
                   ("昨首板", [s for s in cur if s["lb"] == 1]),
                   ("昨2板", [s for s in cur if s["lb"] == 2]),
                   ("昨3板+", [s for s in cur if s["lb"] >= 3])]
    rep.append(table("2. 昨日涨停池状态（现系统候选）", pool_groups))

    zt_all = [s for s in buy if s["lb"] >= 1]
    rep.append(table("2b. 昨涨停股（不限高开）按今日高开", bucket(zt_all, "gap", [-10, -3, 0, 2, 4, 6, 8, 10.5, 21])))

    pooled = [s for s in buy if s["lb"] >= 1 and s["y_fbt"] is not None]
    rep.append(table("3a. 昨涨停：首次封板时间", bucket(pooled, "y_fbt", [92500, 93100, 100000, 110000, 133000, 143000, 150100],
                                                fmt="{lo}~{hi}")))
    rep.append(table("3b. 昨涨停：炸板次数", bucket(pooled, "y_open_num", [0, 1, 2, 4, 100])))
    rep.append(table("3c. 昨涨停：封单额(元)", bucket(pooled, "y_seal", [0, 2e7, 5e7, 1e8, 3e8, 1e12])))
    types = sorted({s["y_type"] for s in pooled if s["y_type"]})
    rep.append(table("3d. 昨涨停：板型", [(t, [s for s in pooled if s["y_type"] == t]) for t in types]))

    rep.append(table("4. 流通市值(亿，现值近似)（现系统候选）", bucket(cur, "mcap", [0, 30, 50, 100, 200, 500, 1e6])))
    rep.append(table("5. 昨日成交额(元)（现系统候选）", bucket(cur, "y_amt", [0, 1e8, 3e8, 6e8, 1e9, 3e9, 1e13])))
    rep.append(table("6. 前5日涨幅（现系统候选）", bucket(cur, "prev5", [-50, -5, 0, 5, 10, 20, 40, 300])))

    rep.append(table("7a. 情绪：昨日炸板率（现系统候选）", bucket(cur, "y_break_rate", [0, 20, 25, 30, 35, 40, 100])))
    rep.append(table("7b. 情绪：昨日涨停家数（现系统候选）", bucket(cur, "y_zt_num", [0, 40, 60, 80, 100, 1000])))
    rep.append(table("7c. 情绪：前一日昨涨停溢价(开→收,%)（现系统候选）", bucket(cur, "y_zt_premium", [-20, -2, -1, 0, 1, 2, 20])))

    # 按日：候选等权 vs 全市场
    rep.append("\n### 8. 逐日：现系统候选等权 vs 全市场等权（开→收）\n")
    rep.append("| 日期 | 昨炸板率 | 昨涨停数 | 候选数 | 候选胜率 | 候选均值 | 全市场均值 | 一字板 |")
    rep.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    by_d = defaultdict(list)
    all_d = defaultdict(list)
    for s in cur:
        by_d[s["date"]].append(s)
    for s in buy:
        all_d[s["date"]].append(s["ret_oc"])
    unb = defaultdict(int)
    for s in samples:
        if s["unbuyable"]:
            unb[s["date"]] += 1
    for d in sorted(by_d):
        a = stats(by_d[d])
        r0 = by_d[d][0]
        br = f"{r0['y_break_rate']:.0f}%" if r0["y_break_rate"] is not None else "-"
        rep.append(f"| {d} | {br} | {r0['y_zt_num'] or '-'} | {a['n']} | {a['win']:.1f}% | {a['mean']:.2f} | "
                   f"{st.mean(all_d[d]):.2f} | {unb[d]} |")

    (ROOT / "factor_report.md").write_text("\n".join(rep) + "\n")
    print(f"report -> {ROOT / 'factor_report.md'}  samples={len(samples)} days={len(dates)}")


if __name__ == "__main__":
    main()
