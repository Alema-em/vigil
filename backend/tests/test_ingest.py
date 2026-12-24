"""GET /health and POST /transactions against the ASGI app."""

from decimal import Decimal
from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import func, select

from app.db import TransactionRow, get_session_factory
from tests.helpers import transaction_payload


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "model_ready" in body
    assert isinstance(body["model_ready"], bool)


async def test_post_persists_transaction(client: AsyncClient) -> None:
    payload = transaction_payload(amount="19.99", account_id="acc_store")
    response = await client.post("/transactions", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert body["account_id"] == "acc_store"
    assert Decimal(body["amount"]) == Decimal("19.99")
    assert body["timestamp"].startswith("2026-01-15T12:00:00")

    async with get_session_factory()() as session:
        row = (
            await session.execute(
                select(TransactionRow).where(TransactionRow.id == UUID(payload["id"]))
            )
        ).scalar_one()
    assert row.account_id == "acc_store"
    assert row.amount == Decimal("19.99")
    assert row.merchant_category == "grocery"


async def test_duplicate_id_is_conflict(client: AsyncClient) -> None:
    payload = transaction_payload()
    first = await client.post("/transactions", json=payload)
    second = await client.post("/transactions", json=payload)
    assert first.status_code == 201
    assert second.status_code == 409


async def test_invalid_body_is_unprocessable(client: AsyncClient) -> None:
    response = await client.post(
        "/transactions",
        json=transaction_payload(amount="-5", lat=120, timestamp="2026-01-15T00:00:00"),
    )
    assert response.status_code == 422


async def test_missing_field_is_unprocessable(client: AsyncClient) -> None:
    payload = transaction_payload()
    del payload["device_id"]
    response = await client.post("/transactions", json=payload)
    assert response.status_code == 422


async def test_numeric_amount_is_stored(client: AsyncClient) -> None:
    payload = transaction_payload(id=str(uuid4()), amount=8)
    response = await client.post("/transactions", json=payload)
    assert response.status_code == 201
    assert Decimal(response.json()["amount"]) == Decimal("8.00")


async def test_two_distinct_rows(client: AsyncClient) -> None:
    assert (await client.post("/transactions", json=transaction_payload())).status_code == 201
    assert (await client.post("/transactions", json=transaction_payload())).status_code == 201
    async with get_session_factory()() as session:
        count = (
            await session.execute(select(func.count()).select_from(TransactionRow))
        ).scalar_one()
    assert count == 2
