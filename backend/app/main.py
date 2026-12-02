# backend/app/main.py
"""uvicorn 入口：app.main:app —— 初始化存储/LiveState/调度器。

启动即拉起调度协程（相位逻辑保证非交易时段空转、竞价窗口自动进入采集）。
"""
import asyncio
import logging
from contextlib import asynccontextmanager

from app import paths
from app.api import create_app
from app.collector import LiveState
from app.scheduler import Scheduler
from app.storage import Store

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
# Docker 内本文件在 /app/app/main.py，parents[2]=/（卷外）→ 用 AR_DATA_DIR 显式指定
DATA = paths.data_dir() / "auction.db"
store = Store(str(DATA))
store.init_schema()
live = LiveState()
app = create_app(store, live)


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.get_event_loop().create_task(Scheduler(store, live).run_forever())
    yield
    task.cancel()


app.router.lifespan_context = lifespan
