"""Entrypoint Single-Origin FastAPI untuk Whenyhh.ai (bind ketat ke 127.0.0.1:8000)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db.connection import DEFAULT_DB_PATH, get_connection, init_db
from app.engine.seed_loader import ensure_default_seeds
from app.routers import memory, scenarios, system, turns

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Inisialisasi SQLite WAL/STRICT dan muat 3 skenario bawaan saat server menyala."""
    db_path = os.environ.get("WHENYHH_DB_PATH", DEFAULT_DB_PATH)
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        ensure_default_seeds(conn)
    finally:
        conn.close()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Whenyhh.ai",
        description="Externalized State Engine O(1) & Git-DAG Branching Scenario Workbench",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Daftarkan seluruh router API SEBELUM StaticFiles agar /api/* dan /healthz tidak tertimpa
    application.include_router(system.router)
    application.include_router(scenarios.router)
    application.include_router(scenarios.folders_router)
    application.include_router(turns.router)
    application.include_router(memory.router)

    # Arsitektur Single-Origin lokal: disajikan pada origin yang sama (127.0.0.1)
    if STATIC_DIR.exists():
        application.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

    return application


app = create_app()
