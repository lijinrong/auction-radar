# backend/tests/test_config.py
import pytest
from app.config import DEFAULT_PARAMS, validate_params, params_from_dict

def test_default_params_valid():
    assert validate_params(DEFAULT_PARAMS) == []

def test_rejects_inverted_gap_range():
    bad = {**DEFAULT_PARAMS, "gap_ranges": {**DEFAULT_PARAMS["gap_ranges"], "sh_main": [7.0, 2.0]}}
    errs = validate_params(bad)
    assert any("sh_main" in e and "倒置" in e for e in errs)

def test_rejects_negative_weight():
    bad = {**DEFAULT_PARAMS, "weights": {**DEFAULT_PARAMS["weights"], "gap": -5}}
    assert validate_params(bad) != []

def test_rejects_unknown_board_key():
    bad = {**DEFAULT_PARAMS, "gap_ranges": {**DEFAULT_PARAMS["gap_ranges"], "nyse": [1, 5]}}
    assert validate_params(bad) != []

def test_rejects_missing_key():
    d = {k: v for k, v in DEFAULT_PARAMS.items() if k != "min_amount"}
    assert validate_params(d) != []

def test_params_from_dict_roundtrip():
    assert params_from_dict(DEFAULT_PARAMS) == DEFAULT_PARAMS

def test_params_from_dict_raises():
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "min_vol_ratio": -1})

# ── I4 修复：类型混淆必须 422 而非 500 ──────────────────────
def test_rejects_non_dict_sections():
    for key in ("weights", "gap_ranges"):
        with pytest.raises(ValueError):
            params_from_dict({**DEFAULT_PARAMS, key: "abc"})

def test_rejects_non_numeric_weight():
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "weights": {**DEFAULT_PARAMS["weights"], "gap": "x"}})

def test_rejects_bool_as_number():
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "min_amount": True})

def test_rejects_nan_and_inf():
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "min_amount": float("nan")})
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "min_vol_ratio": float("inf")})


# ── 三期：新键校验 + 旧存档迁移 ──────────────────────────────
def test_rejects_bad_new_keys():
    for k, v in (("exclude_downtrend", "yes"), ("rally_threshold", 0), ("min_prev_amount", -1)):
        assert validate_params({**DEFAULT_PARAMS, k: v}) != []


def test_migrate_legacy_defaults_to_new():
    from app.config import LEGACY_GAP_RANGES, LEGACY_WEIGHTS, migrate_params
    old = {k: v for k, v in DEFAULT_PARAMS.items()
           if k not in ("exclude_downtrend", "rally_threshold", "min_prev_amount")}
    old = {**old, "weights": dict(LEGACY_WEIGHTS), "gap_ranges": dict(LEGACY_GAP_RANGES),
           "watchlist": ["600000"]}
    m = params_from_dict(migrate_params(old))
    assert m["weights"] == DEFAULT_PARAMS["weights"]
    assert m["gap_ranges"] == DEFAULT_PARAMS["gap_ranges"]
    assert m["watchlist"] == ["600000"]               # 用户数据保留


def test_migrate_keeps_user_custom_weights():
    from app.config import migrate_params
    custom = {**DEFAULT_PARAMS, "weights": {"gap": 50, "amount": 10, "vol_ratio": 10, "pool": 30}}
    m = params_from_dict(migrate_params(custom))
    assert m["weights"]["gap"] == 50 and m["weights"]["theme"] == DEFAULT_PARAMS["weights"]["theme"]
