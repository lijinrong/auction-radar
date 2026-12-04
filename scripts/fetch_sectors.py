"""拉新浪板块成分：申万二级行业 + 概念板块 → research/data/sectors.json

产出：{"industry": {code: 行业名}, "concepts": {code: [概念名, ...]}, "nodes": {...}}
注意：成分是"当前"口径，回看一个月内基本稳定，可接受。
"""
import json
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "research" / "data"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/117.0.0.0 Safari/537.36",
      "Referer": "https://vip.stock.finance.sina.com.cn/"}
BASE = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"


def get_json(url: str, retries: int = 4):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            txt = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
            return json.loads(txt) if txt.strip() not in ("", "null") else []
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(3 * (i + 1))


def find_group(tree, name):
    if isinstance(tree, list):
        if tree and tree[0] == name and len(tree) > 1 and isinstance(tree[1], list):
            return tree[1]
        for x in tree:
            r = find_group(x, name)
            if r is not None:
                return r
    return None


def members(node: str) -> list:
    codes, page = [], 1
    while True:
        rows = get_json(f"{BASE}Market_Center.getHQNodeData?page={page}&num=100"
                        f"&sort=symbol&asc=1&node={node}")
        codes += [r["code"] for r in rows or []]
        if not rows or len(rows) < 100:
            return codes
        page += 1
        time.sleep(0.3)


def main():
    tree = get_json(BASE + "Market_Center.getHQNodes")
    out = {"industry": {}, "concepts": {}, "nodes": {}}
    for group, kind in (("申万二级", "industry"), ("概念板块", "concepts")):
        nodes = find_group(tree, group) or []
        print(f"{group}: {len(nodes)} nodes", flush=True)
        for i, n in enumerate(nodes, 1):
            name, node = n[0], n[2]
            try:
                cs = members(node)
            except Exception as e:
                print(f"  {name} failed: {e}", flush=True)
                continue
            out["nodes"][node] = {"name": name, "kind": kind, "n": len(cs)}
            for c in cs:
                if kind == "industry":
                    out["industry"][c] = name
                else:
                    out["concepts"].setdefault(c, []).append(name)
            if i % 40 == 0:
                print(f"  {group} {i}/{len(nodes)}", flush=True)
            time.sleep(0.3)
    (OUT / "sectors.json").write_text(json.dumps(out, ensure_ascii=False))
    print(f"done: industry {len(out['industry'])} stocks, concepts {len(out['concepts'])} stocks")


if __name__ == "__main__":
    main()
