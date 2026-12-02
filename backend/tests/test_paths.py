# backend/tests/test_paths.py
from pathlib import Path

from app import paths


def test_data_dir_default():
    assert paths.data_dir() == Path(paths.__file__).resolve().parents[2] / "data"


def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("AR_DATA_DIR", str(tmp_path))
    assert paths.data_dir() == tmp_path
