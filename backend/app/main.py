from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from .api import router
from .config import settings
from .db import get_db

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(title="SDLC-AI API", version="0.4.0", lifespan=lifespan)
app.include_router(router, prefix="/api")

@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Base de datos no disponible") from exc
    return {"status": "ok"}


@app.get("/api/runtime")
def runtime():
    live = settings.uses_live_provider
    return {"mode": "live" if live else "demo", "configured_model": settings.ai_model if live else None}

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/demo", StaticFiles(directory=STATIC_DIR), name="demo")


@app.get("/", include_in_schema=False)
def demonstration():
    return FileResponse(STATIC_DIR / "index.html")
