"""Shared values for API tests."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.models import Transaction

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

T0 = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def make_tx(offset_seconds: float = 0, **overrides: object) -> Transaction:
    """A valid Transaction at T0 + offset_seconds. Override any field by keyword."""
    fields: dict[str, object] = {
        "id": uuid4(),
        "card_id": "card_1",
        "account_id": "acc_1",
        "merchant_id": "mer_1",
        "merchant_category": "grocery",
        "amount": "20.00",
        "currency": "USD",
        "lat": 40.7128,
        "lon": -74.006,
        "device_id": "dev_1",
        "timestamp": T0 + timedelta(seconds=offset_seconds),
    }
    fields.update(overrides)
    return Transaction.model_validate(fields)


def transaction_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": str(uuid4()),
        "card_id": "card_1",
        "account_id": "acc_1",
        "merchant_id": "mer_1",
        "merchant_category": "grocery",
        "amount": "19.99",
        "currency": "USD",
        "lat": 40.7128,
        "lon": -74.006,
        "device_id": "dev_1",
        "timestamp": "2026-01-15T12:00:00Z",
    }
    payload.update(overrides)
    return payload
