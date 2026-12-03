# backend/tests/test_quality.py
from app.quality import board_quality

def test_perfect_board_early_seal():
    assert board_quality(93500, 0, 8e8) == 1.0        # 早封+零炸+大封单

def test_late_fragile_board():
    q = board_quality(145800, 3, 3e7)
    assert q < 0.3

def test_missing_fields_default_half():
    assert board_quality(None, None, None) == 0.5

def test_bounds():
    assert 0 <= board_quality(110000, 2, 1e8) <= 1
