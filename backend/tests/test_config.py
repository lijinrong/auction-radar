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
