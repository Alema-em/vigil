"""Shared fixtures. Tests use in-memory SQLite and fakeredis, not Postgres and Redis."""

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from app.main import app
from tests.helpers import TEST_DATABASE_URL


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = FakeAsyncRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.flushall()
        await client.aclose()


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch, redis: Redis) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    # Keep API tests independent of a trained artifact on disk.
    monkeypatch.setenv("ANOMALY_MODEL_PATH", "models/missing-test-model.joblib")
    monkeypatch.setattr("app.main.create_redis_client", lambda _settings: redis)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http
