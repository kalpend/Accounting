"""Ledger: a Sage 300-style accounting web application (Security + General Ledger)."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .catalog import sync_catalog
from .db import Base, SessionLocal, engine
from .models import DB_RULES_SQL
from .routers import admin, auth, bank, gl, jobcost, subledger


def init_db() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(DB_RULES_SQL))
    with SessionLocal() as db:
        sync_catalog(db)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Ledger", version="0.1.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(gl.router)
app.include_router(jobcost.router)
app.include_router(bank.router)
app.include_router(subledger.router)  # last: its /api/{ledger} prefix is a pattern


@app.get("/api/health")
def health():
    return {"status": "ok"}


# Serve the built React app (frontend/dist) with client-side routing fallback.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
