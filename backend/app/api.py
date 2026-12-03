# backend/app/api.py
"""FastAPI 应用工厂：/api/* 六端点 + 托管前端构建产物。"""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import params_from_dict

CN = ZoneInfo("Asia/Shanghai")
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _today() -> str:
    return datetime.now(CN).date().isoformat()


def create_app(store, live) -> FastAPI:
    app = FastAPI(title="auction-radar")
    # 小范围分享、无 cookie/鉴权 → 通配 CORS 不与凭证组合，符合安全规则
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                       allow_headers=["*"])

    def _phase() -> str:
        from app import scheduler
        return getattr(scheduler, "CURRENT_PHASE", "idle")

    @app.get("/api/live")
    def api_live():
        snap = live.snapshot()
        return {"phase": _phase(), "trading_day": _today(), **snap}

    @app.get("/api/final")
    def api_final(date: str | None = None):
        d = date or _today()
        rec = store.get_final(d)
        if not rec:
            raise HTTPException(404, f"{d} 无定版结果")
        return {"date": d, **rec}

    @app.get("/api/history/dates")
    def api_dates():
        return {"dates": store.final_dates()}

    @app.get("/api/settings")
    def get_settings():
        return store.get_settings()

    @app.put("/api/settings")
    def put_settings(payload: dict):
        try:
            params = params_from_dict(payload)
        except ValueError as e:
            raise HTTPException(422, str(e))
        store.set_settings(params)
        return params

    @app.get("/api/settle")
    def api_settle(date: str | None = None):
        d = date or _today()
        rec = store.get_settle(d)
        if not rec:
            raise HTTPException(404, f"{d} 无结算记录")
        return rec

    @app.get("/api/stats")
    def api_stats():
        return store.get_stats()

    @app.get("/api/status")
    def api_status():
        snap = live.snapshot()
        return {"phase": _phase(), "last_round_ts": snap["ts"], "health": snap["health"]}

    if _DIST.exists():
        app.mount("/", StaticFiles(directory=_DIST, html=True), name="static")
    else:
        @app.get("/")
        def index():
            return {"msg": "frontend not built"}
    return app
