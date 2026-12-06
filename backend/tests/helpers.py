"""Shared values for API tests."""

from uuid import uuid4

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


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
