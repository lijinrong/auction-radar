# backend/tests/test_ths.py
import json
from pathlib import Path

import pytest

from app.sources.ths import ths_hot, ths_limit_reason

FIX = Path(__file__).parent / "fixtures"


def test_ths_hot_parses_fixture():
    d = json.loads((FIX / "ths_hot.json").read_text())
    rows = ths_hot("2026-12-03", _transport=lambda url, params: d)
    assert rows and {"code", "name", "reason"} <= set(rows[0])
    assert all(len(r["code"]) == 6 for r in rows)
    assert any("芯片" in (r["reason"] or "") for r in rows)   # 大唐电信题材


def test_ths_hot_bad_payload():
    with pytest.raises(RuntimeError):
        ths_hot("2026-12-03", _transport=lambda url, params: {"data": "not-a-list"})


def test_ths_limit_reason_parses_fixture():
    d = json.loads((FIX / "ths_limit_yday.json").read_text())
    m = ths_limit_reason("20261202", _transport=lambda url, params: d)
    assert "002197" in m                                     # 证通电子(昨日5板)
    z = m["002197"]
    assert z["reason"] and "算力" in z["reason"]
    assert z["board_type"] in ("换手板", "一字板", "T字板")
    assert z["seal_amount"] >= 0


def test_ths_limit_reason_missing_reason_is_none():
    d = json.loads((FIX / "ths_limit_yday.json").read_text())
    d["data"]["info"] = d["data"]["info"][:1] + [{"code": "300001", "name": "x"}]
    m = ths_limit_reason("20261202", _transport=lambda url, params: d)
    assert m["300001"]["reason"] is None
