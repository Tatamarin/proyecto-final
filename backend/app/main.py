from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .api import router
from .config import Settings, settings
from .db import get_db
from .security import RenderMiddleware

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(config: Settings = settings) -> FastAPI:
    app = FastAPI(
        title="SDLC-AI API", version="0.5.0",
        openapi_url=None if config.production else "/openapi.json",
    )
    app.state.public_origin = config.render_external_url
    if config.production:
        app.add_middleware(RenderMiddleware, origin=config.render_external_url)
    app.include_router(router, prefix="/api")

    @app.get("/livez", include_in_schema=False)
    def live():
        # Los sondeos frecuentes de Render no deben mantener activo el cómputo de Neon.
        return {"status": "ok"}

    @app.get("/health")
    def health(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "Base de datos no disponible") from exc
        return {"status": "ok"}

    @app.get("/api/runtime")
    def runtime():
        live = config.uses_live_provider
        info = {"mode": "live" if live else "demo", "configured_model": config.ai_model if live else None}
        if config.production:
            info["docs_enabled"] = False
        return info

    app.mount("/demo", StaticFiles(directory=STATIC_DIR), name="demo")

    @app.get("/", include_in_schema=False)
    def portal():
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
