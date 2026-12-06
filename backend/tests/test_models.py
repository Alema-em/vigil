"""Transaction schema: positive amount, valid coordinates, aware timestamp."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models import Transaction
from tests.helpers import transaction_payload


def test_valid_transaction_normalizes_to_utc() -> None:
    transaction = Transaction.model_validate(
        transaction_payload(timestamp="2026-01-15T05:00:00+05:00", amount="10.5")
    )
    assert transaction.timestamp == datetime(2026, 1, 15, 0, 0, tzinfo=UTC)
    assert transaction.amount == Decimal("10.50")
    assert transaction.timestamp.tzinfo is not None


def test_zulu_timestamp_and_numeric_amount() -> None:
    transaction = Transaction.model_validate(transaction_payload(amount=12.5))
    assert transaction.amount == Decimal("12.50")
    assert transaction.timestamp == datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_strips_identifiers_and_round_trips_json() -> None:
    transaction = Transaction.model_validate(transaction_payload(card_id="  card_9  "))
    assert transaction.card_id == "card_9"
    again = Transaction.model_validate(transaction.model_dump(mode="json"))
    assert again == transaction


@pytest.mark.parametrize(
    "amount",
    ["0", "0.00", "-1.00", "-0.01", "0.001", "10000000000.00"],
)
def test_rejects_bad_amounts(amount: str) -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(amount=amount))


@pytest.mark.parametrize("amount", [float("nan"), float("inf"), float("-inf")])
def test_rejects_non_finite_amounts(amount: float) -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(amount=amount))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lat", 90),
        ("lat", -90),
        ("lon", 180),
        ("lon", -180),
    ],
)
def test_accepts_coordinate_boundaries(field: str, value: float) -> None:
    transaction = Transaction.model_validate(transaction_payload(**{field: value}))
    assert getattr(transaction, field) == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lat", 90.0001),
        ("lat", -90.0001),
        ("lon", 180.0001),
        ("lon", -180.0001),
        ("lat", float("nan")),
        ("lon", float("inf")),
    ],
)
def test_rejects_coordinates_outside_range(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(**{field: value}))


def test_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(timestamp=datetime(2026, 1, 15, 12, 0, 0)))


def test_rejects_naive_iso_timestamp() -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(timestamp="2026-01-15T12:00:00"))


def test_fixed_offset_without_dst_is_accepted() -> None:
    stamp = datetime(2026, 6, 1, 8, 30, tzinfo=timezone(timedelta(hours=-7)))
    transaction = Transaction.model_validate(transaction_payload(timestamp=stamp))
    assert transaction.timestamp == datetime(2026, 6, 1, 15, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "overrides",
    [
        {"currency": "usd"},
        {"currency": "US"},
        {"currency": "USDT"},
        {"card_id": "   "},
        {"account_id": ""},
        {"merchant_id": "x" * 65},
        {"device_id": "\n"},
        {"merchant_category": " "},
        {"extra": "nope"},
    ],
)
def test_rejects_malformed_fields(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Transaction.model_validate(transaction_payload(**overrides))


def test_missing_field_is_rejected() -> None:
    payload = transaction_payload()
    del payload["amount"]
    with pytest.raises(ValidationError):
        Transaction.model_validate(payload)


def test_identifier_at_max_length_is_accepted() -> None:
    transaction = Transaction.model_validate(transaction_payload(account_id="a" * 64))
    assert len(transaction.account_id) == 64
