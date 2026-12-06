"""Table creation and a direct row round-trip on SQLite."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.db import (
    TransactionRow,
    create_tables,
    dispose_engine,
    get_engine,
    get_session_factory,
    init_engine,
    ping,
)
from tests.helpers import TEST_DATABASE_URL


@pytest.fixture
async def database() -> AsyncIterator[None]:
    init_engine(TEST_DATABASE_URL)
    await create_tables()
    try:
        yield
    finally:
        await dispose_engine()


async def test_create_tables_is_idempotent_and_ping_works(database: None) -> None:
    await create_tables()
    await ping()

    def table_names(sync_connection: object) -> list[str]:
        return inspect(sync_connection).get_table_names()

    async with get_engine().connect() as connection:
        names = await connection.run_sync(table_names)
    assert "transactions" in names


async def test_round_trip_returns_aware_utc_timestamp(database: None) -> None:
    transaction_id = uuid4()
    stamp = datetime(2026, 3, 1, 15, 0, tzinfo=UTC)
    async with get_session_factory()() as session:
        session.add(
            TransactionRow(
                id=transaction_id,
                card_id="card_1",
                account_id="acc_1",
                merchant_id="mer_1",
                merchant_category="grocery",
                amount=Decimal("8.50"),
                currency="USD",
                lat=40.0,
                lon=-73.0,
                device_id="dev_1",
                timestamp=stamp,
            )
        )
        await session.commit()

    async with get_session_factory()() as session:
        row = (
            await session.execute(select(TransactionRow).where(TransactionRow.id == transaction_id))
        ).scalar_one()
    assert row.amount == Decimal("8.50")
    assert row.timestamp == stamp
    assert row.timestamp.tzinfo is not None


async def test_negative_amount_violates_check_constraint(database: None) -> None:
    async with get_session_factory()() as session:
        session.add(
            TransactionRow(
                id=uuid4(),
                card_id="card_1",
                account_id="acc_1",
                merchant_id="mer_1",
                merchant_category="grocery",
                amount=Decimal("-1.00"),
                currency="USD",
                lat=40.0,
                lon=-73.0,
                device_id="dev_1",
                timestamp=datetime(2026, 3, 1, tzinfo=UTC),
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
