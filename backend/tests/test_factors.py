# backend/tests/test_factors.py
from app.factors import market_gap, pick_sample, split_tags, theme_features, trend_features


def test_split_tags_drops_noise():
    assert split_tags("算力租赁+华为昇腾+业绩增长") == {"算力租赁", "华为昇腾"}
    assert split_tags(None) == set() and split_tags("") == set()
    assert split_tags("机器人＋减速器") == {"机器人", "减速器"}


def test_trend_features_ma20_and_prev5():
    closes = [{"A": 10.0, "B": 10.0} for _ in range(19)] + [{"A": 12.0, "B": 10.0}]
    f = trend_features(closes)
    assert f["A"]["ma20r"] == round((12 / (10 * 19 / 20 + 12 / 20) - 1) * 100, 2)
    assert f["A"]["prev5"] == 20.0 and f["B"]["ma20r"] == 0.0


def test_trend_features_short_history_is_none():
    f = trend_features([{"A": 10.0}] * 5)
    assert f["A"]["ma20r"] is None and f["A"]["prev5"] is None
    assert trend_features([]) == {}


def test_trend_features_gap_in_history_is_none():
    closes = [{"A": 10.0} for _ in range(20)]
    closes[3] = {}                                   # 某天停牌
    assert trend_features(closes)["A"]["ma20r"] is None


def test_theme_features_main_theme_and_streak():
    days = [
        {"1": "机器人", "2": "机器人", "3": "机器人"},                 # 机器人 3 只
        {"4": "机器人", "5": "机器人", "6": "机器人+减速器", "7": "算力"},   # 机器人 3 只
    ]
    f = theme_features(days)
    assert f["1"] == {"theme": "机器人", "theme_cnt": 3, "theme_streak": 2}
    assert f["6"]["theme"] == "机器人"                # 两个题材里取昨日涨停更多的
    assert f["7"] == {"theme": "算力", "theme_cnt": 1, "theme_streak": 0}
    assert "8" not in f                               # 没涨停过 → 无题材


def test_theme_features_old_theme_cold_yesterday():
    f = theme_features([{"1": "流感"}, {"2": "机器人"}])
    assert f["1"] == {"theme": "流感", "theme_cnt": 0, "theme_streak": 0}


def test_market_gap_median_and_min_sample():
    q = {str(i): {"change_pct": float(i), "amount": 1e6} for i in range(60)}
    assert market_gap(q) == 29.5
    q["x"] = {"change_pct": 99.0, "amount": 0}       # 无成交不计
    assert market_gap(q) == 29.5
    assert market_gap({"a": {"change_pct": 1.0, "amount": 1}}) is None


def test_pick_sample_excludes_st_and_is_even():
    pre = {f"{i:06d}": {"name": "ST坏" if i % 10 == 0 else "好"} for i in range(1000)}
    s = pick_sample(pre, size=100)
    assert len(s) == 100 and all(int(c) % 10 for c in s)
    assert pick_sample({"000001": {"name": "x"}}) == ["000001"]
