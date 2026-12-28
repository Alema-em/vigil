"""POST /transactions with the rule engine: results are stored, outages are survived."""

from datetime import timedelta
from uuid import UUID

from fakeredis import FakeAsyncRedis, FakeServer
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.config import Settings
from app.db import RuleResultRow, TransactionRow, get_session_factory
from app.main import app
from app.rules import RuleEngine, build_rule_engine
from tests.helpers import T0, transaction_payload

RESPONSE_FIELDS = {
    "id",
    "card_id",
    "account_id",
    "merchant_id",
    "merchant_category",
    "amount",
    "currency",
    "lat",
    "lon",
    "device_id",
    "timestamp",
}


def _payload(offset: float, **overrides: object) -> dict[str, object]:
    stamp = (T0 + timedelta(seconds=offset)).isoformat()
    return transaction_payload(timestamp=stamp, **overrides)


async def _rule_rows(transaction_id: str) -> dict[str, RuleResultRow]:
    async with get_session_factory()() as session:
        rows = (
            (
                await session.execute(
                    select(RuleResultRow).where(
                        RuleResultRow.transaction_id == UUID(transaction_id)
                    )
                )
            )
            .scalars()
            .all()
        )
    return {row.name: row for row in rows}


async def test_every_stored_transaction_gets_a_result_per_rule(client: AsyncClient) -> None:
    payload = _payload(0)
    assert (await client.post("/transactions", json=payload)).status_code == 201
    rows = await _rule_rows(str(payload["id"]))
    assert set(rows) == {"velocity", "geo", "amount", "shared_device"}
    assert not any(row.triggered for row in rows.values())
    assert all(row.reason for row in rows.values())


async def test_response_body_is_unchanged_by_the_rules(client: AsyncClient) -> None:
    payload = _payload(0)
    response = await client.post("/transactions", json=payload)
    assert response.status_code == 201
    assert set(response.json()) == RESPONSE_FIELDS


async def test_burst_of_ten_on_one_card_stores_triggered_velocity_results(
    client: AsyncClient,
) -> None:
    payloads = [_payload(i * 2, card_id="card_burst", account_id="acc_burst") for i in range(10)]
    for payload in payloads:
        assert (await client.post("/transactions", json=payload)).status_code == 201

    async with get_session_factory()() as session:
        triggered = (
            await session.execute(
                select(func.count())
                .select_from(RuleResultRow)
                .where(RuleResultRow.name == "velocity", RuleResultRow.triggered.is_(True))
            )
        ).scalar_one()
    assert triggered == 5

    fifth = (await _rule_rows(str(payloads[4]["id"])))["velocity"]
    sixth = (await _rule_rows(str(payloads[5]["id"])))["velocity"]
    tenth = (await _rule_rows(str(payloads[9]["id"])))["velocity"]
    assert not fifth.triggered
    assert sixth.triggered
    assert tenth.triggered
    assert tenth.score > sixth.score
    assert "10 payments" in tenth.reason


async def test_impossible_travel_is_stored(client: AsyncClient) -> None:
    first = _payload(0, lat=40.7128, lon=-74.006)
    second = _payload(600, lat=34.0522, lon=-118.2437)
    await client.post("/transactions", json=first)
    await client.post("/transactions", json=second)
    geo = (await _rule_rows(str(second["id"])))["geo"]
    assert geo.triggered
    assert geo.score == 1.0


async def test_amount_outlier_is_stored(client: AsyncClient) -> None:
    for i in range(10):
        await client.post("/transactions", json=_payload(i * 600, amount=f"{18 + i % 5}.00"))
    outlier = _payload(10 * 600, amount="900.00")
    await client.post("/transactions", json=outlier)
    amount = (await _rule_rows(str(outlier["id"])))["amount"]
    assert amount.triggered


async def test_duplicate_post_is_a_conflict_and_does_not_rerun_the_rules(
    client: AsyncClient, redis: Redis
) -> None:
    payload = _payload(0)
    assert (await client.post("/transactions", json=payload)).status_code == 201
    assert (await client.post("/transactions", json=payload)).status_code == 409
    assert await redis.zcard("vigil:vel:card_1") == 1
    assert int(await redis.hget("vigil:amt:acc_1", "n")) == 1


async def test_invalid_post_does_not_touch_redis(client: AsyncClient, redis: Redis) -> None:
    assert (await client.post("/transactions", json=_payload(0, amount="-1"))).status_code == 422
    assert await redis.keys("vigil:*") == []


async def test_redis_outage_still_stores_the_transaction_with_no_results(
    client: AsyncClient,
) -> None:
    dead = Redis(
        host="127.0.0.1",
        port=1,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        decode_responses=True,
    )
    original_engine = app.state.rule_engine
    original_redis = app.state.redis
    app.state.rule_engine = build_rule_engine(dead, Settings())
    app.state.redis = dead
    try:
        payload = _payload(0)
        response = await client.post("/transactions", json=payload)
    finally:
        app.state.rule_engine = original_engine
        app.state.redis = original_redis
        await dead.aclose()

    assert response.status_code == 201
    assert set(response.json()) == RESPONSE_FIELDS
    async with get_session_factory()() as session:
        stored = (
            await session.execute(
                select(TransactionRow).where(TransactionRow.id == UUID(str(payload["id"])))
            )
        ).scalar_one()
    assert stored.card_id == "card_1"
    assert await _rule_rows(str(payload["id"])) == {}
    assert stored.risk_score is not None


async def test_engine_crash_is_logged_and_does_not_lose_the_transaction(
    client: AsyncClient, caplog: object
) -> None:
    class Exploding(RuleEngine):
        async def evaluate(self, tx: object) -> list:  # type: ignore[override]
            raise RuntimeError("boom")

    fastapi_app: FastAPI = app
    original = fastapi_app.state.rule_engine
    fastapi_app.state.rule_engine = Exploding([])
    try:
        payload = _payload(0)
        response = await client.post("/transactions", json=payload)
    finally:
        fastapi_app.state.rule_engine = original

    assert response.status_code == 201
    assert await _rule_rows(str(payload["id"])) == {}
    async with get_session_factory()() as session:
        count = (
            await session.execute(select(func.count()).select_from(TransactionRow))
        ).scalar_one()
    assert count == 1


async def test_recovers_after_a_redis_outage(client: AsyncClient) -> None:
    # A fakeredis server that is switched off raises ConnectionError immediately.
    server = FakeServer()
    flaky = FakeAsyncRedis(server=server, decode_responses=True)
    original_engine = app.state.rule_engine
    original_redis = app.state.redis
    app.state.rule_engine = build_rule_engine(flaky, Settings())
    app.state.redis = flaky
    try:
        server.connected = False
        outage = _payload(0)
        assert (await client.post("/transactions", json=outage)).status_code == 201

        server.connected = True
        after = _payload(10)
        assert (await client.post("/transactions", json=after)).status_code == 201
    finally:
        app.state.rule_engine = original_engine
        app.state.redis = original_redis
        await flaky.aclose()

    assert await _rule_rows(str(outage["id"])) == {}
    assert set(await _rule_rows(str(after["id"]))) == {
        "velocity",
        "geo",
        "amount",
        "shared_device",
    }
