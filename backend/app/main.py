"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from app.config import get_settings
from app.db import create_tables, dispose_engine, init_engine, ping
from app.ingest import router
from app.ml.model import load_anomaly_model
from app.models import HealthResponse
from app.redis_client import create_redis_client
from app.rules import build_rule_engine


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    init_engine(settings.database_url)
    await create_tables()
    redis_client = create_redis_client(settings)
    app.state.redis = redis_client
    app.state.rule_engine = build_rule_engine(redis_client, settings)
    app.state.anomaly_model = load_anomaly_model(Path(settings.anomaly_model_path))
    try:
        yield
    finally:
        await redis_client.aclose()
        await dispose_engine()


app = FastAPI(title="Vigil", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
async def health() -> HealthResponse:
    await ping()
    return HealthResponse(status="ok")
