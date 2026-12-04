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


def test_ths_limit_reason_paginates():
    d = json.loads((FIX / "ths_limit_yday.json").read_text())
    p1 = json.loads(json.dumps(d)); p2 = json.loads(json.dumps(d))
    p1["data"]["info"] = [{"code": "600001", "reason_type": "A"}]
    p2["data"]["info"] = [{"code": "600002", "reason_type": "B"}]
    for p in (p1, p2):
        p["data"]["page"] = {"limit": 200, "total": 2, "count": 2, "page": 1}
    calls = []

    def tr(url, params):
        calls.append(params["page"])
        return p1 if params["page"] == 1 else p2
    m = ths_limit_reason("20261130", _transport=tr)
    assert calls == [1, 2] and set(m) == {"600001", "600002"}


def test_default_transport_appends_query_with_ampersand(monkeypatch):
    from app.sources import ths as m
    seen = {}

    class R:
        def read(self):
            return b'{"data": {"info": [], "page": {"count": 1}}}'
    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout: seen.setdefault("u", req.full_url) and R())
    m.ths_limit_reason("20261202")
    assert seen["u"].count("?") == 1 and "&date=20261202" in seen["u"]
