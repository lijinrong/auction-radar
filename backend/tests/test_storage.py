# backend/tests/test_storage.py
from app.storage import Store
from app.config import DEFAULT_PARAMS


def make_store(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    s.init_schema()
    return s

def test_settings_roundtrip(tmp_path):
    s = make_store(tmp_path)
    assert s.get_settings() == DEFAULT_PARAMS
    p = {**DEFAULT_PARAMS, "min_amount": 5e7}
    s.set_settings(p)
    assert s.get_settings()["min_amount"] == 5e7

def test_settings_corrupt_falls_back(tmp_path):
    s = make_store(tmp_path)
    s._conn.execute("INSERT OR REPLACE INTO settings VALUES ('scoring', 'not-json')")
    s._conn.commit()
    assert s.get_settings() == DEFAULT_PARAMS          # 损坏回退默认

def test_final_roundtrip_and_dates(tmp_path):
    s = make_store(tmp_path)
    assert s.get_final("2026-12-02") is None
    s.save_final("2026-12-02", "09:25:30", [{"code": "600000"}], DEFAULT_PARAMS)
    assert s.get_final("2026-12-02")["rows"][0]["code"] == "600000"
    assert s.final_dates() == ["2026-12-02"]
    s.save_final("2026-12-02", "09:25:31", [{"code": "600001"}], DEFAULT_PARAMS)  # REPLACE 语义
    assert len(s.final_dates()) == 1
    assert s.get_final("2026-12-02")["rows"][0]["code"] == "600001"

def test_round_latest(tmp_path):
    s = make_store(tmp_path)
    s.save_round("2026-12-02", "09:21:00", 5, [], {})
    s.save_round("2026-12-02", "09:21:10", 6, [{"code": "600000"}], {"tencent": "ok"})
    r = s.latest_round("2026-12-02")
    assert r["round_no"] == 6 and r["health"] == {"tencent": "ok"}
    assert s.latest_round("2026-12-03") is None

def test_preload_and_stocks(tmp_path):
    s = make_store(tmp_path)
    s.save_preload("2026-12-02", {"600000": {"pool": "first_board"}})
    assert s.get_preload("2026-12-02")["600000"]["pool"] == "first_board"
    assert s.get_preload("2026-12-03") is None
    s.upsert_stocks([{"code": "600000", "name": "x", "board": "sh_main",
                      "prev_close": 10.0, "prev_amount": 1e8}])
    n = s._conn.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]
    assert n == 1

# ── 二期 T5：settle 存储与聚合 ────────────────────────────────
def _payload(avg):
    return {"rows": [{"code": "600000", "ret_pct": avg, "unbuyable": False,
                      "limit_touch": avg > 5}],
            "summary": {"n": 1, "n_buyable": 1, "win": 1 if avg > 0 else 0,
                        "win_rate": 100.0 if avg > 0 else 0.0, "avg_ret": avg,
                        "limit_touch_count": 1 if avg > 5 else 0, "unbuyable_count": 0,
                        "skipped": []}}

def test_settle_roundtrip_and_dates(tmp_path):
    s = make_store(tmp_path)
    assert s.get_settle("2026-12-03") is None
    s.save_settle("2026-12-03", "15:05:10", _payload(2.0))
    rec = s.get_settle("2026-12-03")
    assert rec["summary"]["avg_ret"] == 2.0 and rec["ts"] == "15:05:10"
    assert s.settle_dates() == ["2026-12-03"]

def test_get_stats_aggregation(tmp_path):
    s = make_store(tmp_path)
    s.save_settle("2026-12-03", "15:05:10", _payload(2.0))
    s.save_settle("2026-12-04", "15:05:10", _payload(-1.0))
    st = s.get_stats()
    assert st["days"] == 2 and st["total"] == 2
    assert st["win_rate"] == 50.0 and st["avg_ret"] == 0.5 and st["cum_ret"] == 1.0
    assert st["best"]["date"] == "2026-12-03" and st["worst"]["date"] == "2026-12-04"
    assert st["dates"] == ["2026-12-04", "2026-12-03"]   # settle_dates 倒序

def test_get_stats_empty(tmp_path):
    st = make_store(tmp_path).get_stats()
    assert st["days"] == 0 and st["win_rate"] is None and st["avg_ret"] is None
    assert st["best"] is None and st["worst"] is None


def test_daily_cache_roundtrip_and_prune(tmp_path):
    s = Store(str(tmp_path / "t.db")); s.init_schema()
    assert s.get_daily("closes", "2026-12-01") is None
    s.put_daily("closes", "2026-12-01", {"600000": 10.0})
    s.put_daily("closes", "2026-12-02", {"600000": 10.5})
    assert s.get_daily("closes", "2026-12-02") == {"600000": 10.5}
    s.prune_daily("closes", "2026-12-02")
    assert s.get_daily("closes", "2026-12-01") is None
    assert s.get_daily("closes", "2026-12-02") is not None


def test_legacy_settings_migrated_on_read(tmp_path):
    import json
    from app.config import LEGACY_WEIGHTS
    s = Store(str(tmp_path / "t.db")); s.init_schema()
    legacy = {k: v for k, v in DEFAULT_PARAMS.items()
              if k not in ("exclude_downtrend", "rally_threshold", "min_prev_amount")}
    legacy["weights"] = dict(LEGACY_WEIGHTS)
    with s._conn:
        s._conn.execute("INSERT INTO settings VALUES ('scoring', ?)", (json.dumps(legacy),))
    got = s.get_settings()
    assert got["weights"] == DEFAULT_PARAMS["weights"] and got["exclude_downtrend"] is True
