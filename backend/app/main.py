"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.db import create_tables, dispose_engine, init_engine, ping
from app.ingest import router
from app.models import HealthResponse


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    init_engine(settings.database_url)
    await create_tables()
    try:
        yield
    finally:
        await dispose_engine()


app = FastAPI(title="Vigil", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
async def health() -> HealthResponse:
    await ping()
    return HealthResponse(status="ok")
