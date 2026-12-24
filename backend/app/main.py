"""FastAPI application entrypoint."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.alerts import router as alerts_router
from app.config import get_settings
from app.db import create_tables, dispose_engine, init_engine, ping
from app.hub import AlertHub
from app.ingest import router
from app.ml.model import AnomalyModel, load_anomaly_model
from app.models import HealthResponse
from app.redis_client import create_redis_client
from app.rules import build_rule_engine
from app.ws import router as ws_router
from app.ws import run_subscriber


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    init_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )
    await create_tables()
    redis_client = create_redis_client(settings)
    app.state.redis = redis_client
    app.state.rule_engine = build_rule_engine(redis_client, settings)
    app.state.anomaly_model = load_anomaly_model(Path(settings.anomaly_model_path))
    hub = AlertHub()
    app.state.alert_hub = hub
    subscriber = asyncio.create_task(run_subscriber(redis_client, hub))
    app.state.alert_subscriber = subscriber
    try:
        yield
    finally:
        subscriber.cancel()
        with suppress(asyncio.CancelledError):
            await subscriber
        await redis_client.aclose()
        await dispose_engine()


settings = get_settings()
app = FastAPI(title="Vigil", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(alerts_router)
app.include_router(ws_router)


@app.get("/health")
async def health(request: Request) -> HealthResponse:
    await ping()
    model: AnomalyModel = request.app.state.anomaly_model
    return HealthResponse(status="ok", model_ready=model.is_ready)
