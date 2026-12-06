"""Feature parity between the history path and the Redis path."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.ml.features import (
    FEATURE_NAMES,
    FeatureContext,
    features_from_context,
    features_from_history,
    features_from_redis,
)
from app.models import Transaction
from tests.helpers import make_tx


def test_feature_names_are_stable() -> None:
    assert FEATURE_NAMES == (
        "amount_zscore",
        "seconds_since_last",
        "distance_from_home_km",
        "merchant_category_freq",
        "new_device",
        "card_payments_10m",
    )


def test_first_transaction_features() -> None:
    tx = make_tx(0)
    features = features_from_history(tx, [], [])
    values = features.as_dict()
    assert values["amount_zscore"] == 0.0
    assert values["seconds_since_last"] == pytest.approx(30 * 24 * 3600)
    assert values["distance_from_home_km"] == 0.0
    assert values["merchant_category_freq"] == 0.0
    assert values["new_device"] == 1.0
    assert values["card_payments_10m"] == 0.0


def test_history_builds_expected_signals() -> None:
    base = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    prior = [
        make_tx(0, amount="20.00", device_id="dev_a", merchant_category="grocery"),
        make_tx(3600, amount="22.00", device_id="dev_a", merchant_category="grocery"),
        make_tx(7200, amount="21.00", device_id="dev_a", merchant_category="coffee"),
    ]
    # Fix timestamps explicitly for clarity.
    history = []
    for index, tx in enumerate(prior):
        history.append(tx.model_copy(update={"timestamp": base + timedelta(seconds=index * 3600)}))
    current = make_tx(
        0,
        amount="80.00",
        device_id="dev_new",
        merchant_category="grocery",
        lat=40.7128,
        lon=-74.006,
    ).model_copy(update={"timestamp": base + timedelta(seconds=10800)})

    features = features_from_history(current, history, history).as_dict()
    assert features["new_device"] == 1.0
    assert features["merchant_category_freq"] == pytest.approx(2 / 3)
    assert features["seconds_since_last"] == pytest.approx(3600)
    assert features["amount_zscore"] > 3
    assert features["card_payments_10m"] == 0.0


def test_card_payments_in_ten_minutes() -> None:
    base = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    card_hist = [
        make_tx(0).model_copy(update={"timestamp": base + timedelta(seconds=offset)})
        for offset in (0, 30, 60, 500)
    ]
    current = make_tx(0).model_copy(update={"timestamp": base + timedelta(seconds=550)})
    features = features_from_history(current, [], card_hist).as_dict()
    # 30, 60, 500 are inside (550-600, 550] = (-50, 550]; 0 is also inside.
    assert features["card_payments_10m"] == 4


async def test_redis_and_history_features_match(redis: Redis) -> None:
    base = datetime(2026, 2, 1, 15, 0, tzinfo=UTC)
    sequence = []
    for index, amount in enumerate(["18.00", "20.00", "19.00", "55.00"]):
        sequence.append(
            make_tx(
                0,
                id=uuid4(),
                amount=amount,
                device_id="dev_1" if index < 3 else "dev_new",
                merchant_category="grocery" if index != 2 else "coffee",
            ).model_copy(update={"timestamp": base + timedelta(minutes=index * 30)})
        )

    history_vectors = []
    account_hist: list[Transaction] = []
    card_hist: list[Transaction] = []
    for tx in sequence:
        history_vectors.append(features_from_history(tx, account_hist, card_hist).values)
        account_hist.append(tx)
        card_hist.append(tx)

    redis_vectors = []
    for tx in sequence:
        redis_vectors.append((await features_from_redis(redis, tx)).values)

    assert redis_vectors == history_vectors


def test_features_from_context_is_deterministic() -> None:
    tx = make_tx(10, amount="40.00")
    ctx = FeatureContext(
        amount_count=5,
        amount_mean=20.0,
        amount_m2=10.0,
        last_timestamp=tx.timestamp.replace(minute=0),
        home_lat=40.0,
        home_lon=-74.0,
        category_counts={"grocery": 3, "coffee": 2},
        known_devices={"dev_1"},
        recent_card_timestamps=[tx.timestamp.timestamp() - 30],
    )
    assert features_from_context(tx, ctx) == features_from_context(tx, ctx)
