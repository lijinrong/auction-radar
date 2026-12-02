# backend/tests/test_boards.py
import pytest
from app.boards import board_of

@pytest.mark.parametrize("code,expected", [
    ("600519", "sh_main"), ("601318", "sh_main"), ("603286", "sh_main"), ("605111", "sh_main"),
    ("000001", "sz_main"), ("001289", "sz_main"), ("002463", "sz_main"), ("003816", "sz_main"),
    ("300750", "chinext"), ("301111", "chinext"),
    ("688017", "star"), ("689009", "star"),
    ("920982", "bse"), ("832982", "bse"), ("430047", "bse"),
])
def test_board_of_known_prefixes(code, expected):
    assert board_of(code) == expected

def test_board_of_unknown():
    assert board_of("200001") == "unknown"   # 沪 B 股等不在覆盖面
