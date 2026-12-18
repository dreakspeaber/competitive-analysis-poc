import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.config import settings
from app.db import SessionDep, create_db_and_tables
from app.routers import auth, internal, jobs, me, oauth
from app.services import watchdog

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_db_and_tables()
    task = asyncio.create_task(watchdog.loop()) if settings.watchdog_interval_seconds > 0 else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Competitive Analysis POC", version="0.2.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(oauth.router)
app.include_router(jobs.router)
app.include_router(internal.router)


@app.get("/health", tags=["health"])
def health(session: SessionDep) -> dict[str, str]:
    session.connection().execute(text("SELECT 1"))
    return {"status": "ok"}
