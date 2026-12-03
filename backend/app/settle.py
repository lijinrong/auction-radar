# backend/app/settle.py
"""收盘结算（spec §2 口径）：开盘买入/收盘卖出/等权/一字板单列。纯函数。"""


def settle_rows(final_rows: list, quotes: dict) -> dict:
    """final_rows: 定版榜单行(至少含 code/name/pool)；quotes: fetch_batch 输出。

    停牌或无行情的行进 summary["skipped"]（不计入 n）；
    一字板（开盘≥涨停价×0.999 且全天最低未破）unbuyable=True，不计入胜率。
    """
    rows, skipped = [], []
    for f in final_rows:
        code = f["code"]
        q = quotes.get(code)
        if not q or not q.get("open") or q["open"] <= 0:
            skipped.append({"code": code, "name": f.get("name", ""), "reason": "no_trade"})
            continue
        open_, close = q["open"], q["price"]
        low = q.get("low") or min(open_, close)
        lu = q.get("limit_up")
        unbuyable = bool(lu and open_ >= lu * 0.999 and low >= lu * 0.999)
        limit_touch = bool(lu and close >= lu * 0.998)
        rows.append({"code": code, "name": q.get("name") or f.get("name", ""),
                     "pool": f.get("pool"), "open": open_, "close": close,
                     "high": q.get("high"),
                     "ret_pct": round((close / open_ - 1) * 100, 2),
                     "limit_touch": limit_touch, "unbuyable": unbuyable})
    buyable = [r for r in rows if not r["unbuyable"]]
    win = sum(1 for r in buyable if r["ret_pct"] > 0)
    summary = {"n": len(rows), "n_buyable": len(buyable), "win": win,
               "win_rate": round(win / len(buyable) * 100, 1) if buyable else None,
               "avg_ret": round(sum(r["ret_pct"] for r in buyable) / len(buyable), 2)
                          if buyable else None,
               "limit_touch_count": sum(1 for r in rows if r["limit_touch"]),
               "unbuyable_count": len(rows) - len(buyable),
               "skipped": skipped}
    return {"rows": rows, "summary": summary}
