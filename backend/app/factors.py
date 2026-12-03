# backend/app/factors.py
"""预载阶段的历史因子（纯函数）：趋势 + 题材主线。

依据 research/ 下的回测（2026-11-04~12-03，22 个交易日）：
- 趋势：昨收相对 MA20 ≤-3% 的高开（超跌反弹）胜率 25.7%，站上 MA20 的明显更好；
- 主线：个股所属同花顺题材"昨日涨停家数"越多越好（≥6 只胜率 73.9%），持续性也有效。
所有输入都截至昨日，竞价时刻无未来函数。
"""
from collections import defaultdict

# 同花顺涨停原因里的泛标签，不代表炒作主线
NOISE_TAGS = frozenset({"其他", "业绩增长", "预增", "年报增长", "三季报增长", "公告", "重组",
                        "摘帽", "国企改革", "并购重组", "股权转让"})
MA_WINDOW = 20
MAIN_THEME_MIN = 3          # 题材当日涨停 ≥3 只才算"活跃"，用于持续天数


def split_tags(reason: str | None) -> set:
    if not reason:
        return set()
    parts = reason.replace("＋", "+").split("+")
    return {t.strip() for t in parts if t.strip() and t.strip() not in NOISE_TAGS}


def trend_features(closes: list) -> dict:
    """closes：按日期升序的 [{code: close}, ...]，最后一个是昨日。

    返回 {code: {"ma20r": 昨收相对 MA20 偏离%, "prev5": 近 5 日涨幅%}}；
    历史不足的股票对应字段为 None（评分按中性处理）。
    """
    if not closes:
        return {}
    last = closes[-1]
    out: dict = {}
    for code, c in last.items():
        if not c or c <= 0:
            continue
        ma20r = prev5 = None
        if len(closes) >= MA_WINDOW:
            win = [d.get(code) for d in closes[-MA_WINDOW:]]
            if all(x and x > 0 for x in win):
                ma = sum(win) / MA_WINDOW
                ma20r = round((c / ma - 1) * 100, 2)
        if len(closes) >= 6:
            c5 = closes[-6].get(code)
            if c5 and c5 > 0:
                prev5 = round((c / c5 - 1) * 100, 2)
        out[code] = {"ma20r": ma20r, "prev5": prev5}
    return out


def theme_features(days: list) -> dict:
    """days：按日期升序的 [{code: reason_str}, ...]（同花顺涨停揭秘），最后一个是昨日。

    个股题材 = 它在窗口内所有涨停原因标签的并集（没涨停过 → 无题材）；
    所属主线 = 其题材里昨日涨停家数最多的那个；持续天数 = 截至昨日该题材连续"≥3 只涨停"的天数。
    返回 {code: {"theme": str, "theme_cnt": int, "theme_streak": int}}。
    """
    if not days:
        return {}
    counts = []
    stock_tags: dict = defaultdict(set)
    for d in days:
        cnt: dict = defaultdict(int)
        for code, reason in d.items():
            tags = split_tags(reason)
            stock_tags[code] |= tags
            for t in tags:
                cnt[t] += 1
        counts.append(cnt)
    yday = counts[-1]

    def streak(tag: str) -> int:
        k = 0
        for cnt in reversed(counts):
            if cnt.get(tag, 0) >= MAIN_THEME_MIN:
                k += 1
            else:
                break
        return k

    out: dict = {}
    for code, tags in stock_tags.items():
        if not tags:
            continue
        best = max(sorted(tags), key=lambda t: yday.get(t, 0))
        out[code] = {"theme": best, "theme_cnt": yday.get(best, 0), "theme_streak": streak(best)}
    return out


def market_gap(quotes: dict, min_n: int = 50) -> float | None:
    """大盘基准：样本股竞价高开中位数（研究验证与全市场中位一致）。样本太少返回 None。"""
    gaps = sorted(q["change_pct"] for q in quotes.values()
                  if q.get("amount", 0) > 0 and q.get("change_pct") is not None)
    if len(gaps) < min_n:
        return None
    n = len(gaps)
    return round(gaps[n // 2] if n % 2 else (gaps[n // 2 - 1] + gaps[n // 2]) / 2, 2)


def pick_sample(preload: dict, size: int = 300) -> list:
    """从预载股票里等距抽样（排除 ST），用于每轮测大盘竞价高开。"""
    codes = sorted(c for c, v in preload.items()
                   if "ST" not in (v.get("name") or "").upper())
    if len(codes) <= size:
        return codes
    step = len(codes) / size
    return [codes[int(i * step)] for i in range(size)]
