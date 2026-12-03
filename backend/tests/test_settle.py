# backend/tests/test_settle.py
from app.settle import settle_rows

FINAL = [{"code": "600000", "name": "甲", "pool": "lianban-3"},
         {"code": "000001", "name": "乙", "pool": "first_board"},
         {"code": "300001", "name": "丙", "pool": None},
         {"code": "688001", "name": "停牌", "pool": None}]


def quotes(open_, close, low=None, high=None, limit_up=None):
    return {"name": "x", "price": close, "prev_close": 10.0, "open": open_,
            "change_pct": 0, "amount": 1e7, "vol_ratio": None, "float_mcap": 1.0,
            "high": high or max(open_, close), "low": low or min(open_, close),
            "limit_up": limit_up}


def test_normal_day_win_rate():
    q = {"600000": quotes(10.0, 10.5, limit_up=11.0),      # +5%
         "000001": quotes(10.0, 9.8, limit_up=11.0),       # -2%
         "300001": quotes(20.0, 21.0, limit_up=22.0)}      # +5%
    out = settle_rows(FINAL, q)
    assert out["summary"]["n"] == 3 and out["summary"]["n_buyable"] == 3
    assert out["summary"]["win"] == 2 and out["summary"]["win_rate"] == 66.7
    assert out["summary"]["avg_ret"] == round((5.0 - 2.0 + 5.0) / 3, 2)


def test_unbuyable_one_word_board_excluded():
    q = {"600000": quotes(11.0, 11.0, low=11.0, high=11.0, limit_up=11.0),  # 一字板
         "000001": quotes(10.0, 10.3, limit_up=11.0),
         "300001": quotes(20.0, 20.0, limit_up=22.0)}      # 平盘(0%)
    out = settle_rows(FINAL, q)
    s = out["summary"]
    assert s["unbuyable_count"] == 1 and s["n_buyable"] == 2
    ub = [r for r in out["rows"] if r["unbuyable"]]
    assert ub[0]["code"] == "600000" and ub[0]["ret_pct"] == 0.0
    assert s["win"] == 1 and s["win_rate"] == 50.0          # 一字板不进胜率


def test_limit_touch():
    q = {"600000": quotes(10.0, 10.98, limit_up=11.0),      # 收盘触板
         "000001": quotes(10.0, 10.5, limit_up=11.0),
         "300001": quotes(20.0, 21.0, limit_up=22.0)}
    out = settle_rows(FINAL, q)
    assert out["summary"]["limit_touch_count"] == 1
    assert [r for r in out["rows"] if r["limit_touch"]][0]["code"] == "600000"


def test_suspended_goes_skipped_not_crash():
    q = {"600000": quotes(10.0, 10.5, limit_up=11.0),
         "000001": quotes(10.0, 10.5, limit_up=11.0),
         "300001": quotes(0, 0, limit_up=None)}             # 停牌:open=0,limit_up 缺
    out = settle_rows(FINAL, q)
    assert out["summary"]["n"] == 2
    assert sorted(s["code"] for s in out["summary"]["skipped"]) == ["300001", "688001"]
    assert all(s["reason"] == "no_trade" for s in out["summary"]["skipped"])


def test_missing_limit_up_not_unbuyable():
    q = {"600000": quotes(10.0, 10.5, limit_up=None),       # limit_up 缺失
         "000001": quotes(10.0, 10.5, limit_up=11.0),
         "300001": quotes(20.0, 21.0, limit_up=22.0)}
    out = settle_rows(FINAL, q)
    assert all(r["unbuyable"] is False for r in out["rows"])
