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
