# backend/app/paths.py
"""路径解析：本地与 Docker 镜像内都指向正确的 data 目录。

镜像内本文件位于 /app/app/paths.py，parents[2] = /（卷外），故容器必须用
AR_DATA_DIR 环境变量显式指定（docker-compose 已设 /app/data）。
"""
import os
from pathlib import Path


def data_dir() -> Path:
    env = os.environ.get("AR_DATA_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "data"
