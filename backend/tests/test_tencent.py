# backend/tests/test_tencent.py
from pathlib import Path
from app.sources.tencent import fetch_batch, parse_raw

FIX = Path(__file__).parent / "fixtures"

def test_parse_raw_sample():
    raw = (FIX / "tencent_sample.txt").read_text()
    rows = parse_raw(raw)
    assert "600519" in rows and "300750" in rows
    m = rows["600519"]
    assert {"name", "price", "prev_close", "open", "change_pct",
            "amount", "vol_ratio", "float_mcap"} <= set(m)
    assert m["name"] and m["price"] > 0 and m["prev_close"] > 0
    assert m["amount"] >= 0          # 已换算为元

def test_fetch_batch_injectable_transport_and_chunking():
    calls = []
    raw = (FIX / "tencent_sample.txt").read_text()
    def fake_get(url):
        calls.append(url)
        return raw
    rows = fetch_batch(["600519"] * 130, _get=fake_get)   # 130 只 → 至少 3 块
    assert len(calls) >= 3
    assert all("qt.gtimg.cn/q=" in u for u in calls)
    assert "600519" in rows
