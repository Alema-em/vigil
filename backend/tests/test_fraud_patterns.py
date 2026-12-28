"""Fraud injectors: shape, labels, and simulated-time spacing."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.rules.geo import haversine_km
from simulator.accounts import generate_accounts
from simulator.cities import REMOTE_CITIES
from simulator.fraud_patterns import (
    PATTERNS,
    inject_account_takeover,
    inject_account_takeover_local,
    inject_burst,
    inject_card_testing,
    inject_fraud_ring,
    inject_impossible_travel,
    inject_low_and_slow,
    inject_pattern,
)

START = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def _ids():
    return uuid4


@pytest.fixture
def account():
    return generate_accounts(1, seed=11)[0]


def test_card_testing_shape_and_labels(account) -> None:
    import random

    labeled = inject_card_testing(account, START, random.Random(1), _ids())
    assert 6 <= len(labeled) <= 11
    assert all(item.is_fraud and item.pattern == "card_testing" for item in labeled)
    tinies = labeled[:-1]
    large = labeled[-1]
    assert all(item.transaction.amount < 2 for item in tinies)
    assert large.transaction.amount >= account.spend_max
    span = labeled[-1].transaction.timestamp - labeled[0].transaction.timestamp
    assert span <= timedelta(seconds=90)
    tiny_span = tinies[-1].transaction.timestamp - tinies[0].transaction.timestamp
    assert tiny_span <= timedelta(seconds=55)


def test_account_takeover_uses_new_device_and_remote_city(account) -> None:
    import random

    labeled = inject_account_takeover(account, START, random.Random(2), _ids())
    assert len(labeled) == 2
    assert all(item.pattern == "account_takeover" and item.is_fraud for item in labeled)
    devices = {item.transaction.device_id for item in labeled}
    assert devices.isdisjoint(account.devices)
    assert all(item.transaction.device_id.startswith("dev_takeover_") for item in labeled)
    local, remote = labeled[0].transaction, labeled[1].transaction
    assert haversine_km(account.home_lat, account.home_lon, local.lat, local.lon) < 50
    assert haversine_km(account.home_lat, account.home_lon, remote.lat, remote.lon) > 1000
    assert haversine_km(local.lat, local.lon, remote.lat, remote.lon) > 1000
    gap = remote.timestamp - local.timestamp
    assert timedelta(seconds=60) <= gap <= timedelta(minutes=8)
    assert remote.amount > local.amount


def test_burst_shape(account) -> None:
    import random

    labeled = inject_burst(account, START, random.Random(3), _ids())
    assert 15 <= len(labeled) <= 25
    assert all(item.pattern == "burst" for item in labeled)
    span = labeled[-1].transaction.timestamp - labeled[0].transaction.timestamp
    assert span <= timedelta(seconds=120)
    merchants = {item.transaction.merchant_id for item in labeled}
    assert len(merchants) >= 3


def test_impossible_travel_two_far_cities(account) -> None:
    import random

    labeled = inject_impossible_travel(account, START, random.Random(4), _ids())
    assert len(labeled) == 2
    assert all(item.pattern == "impossible_travel" for item in labeled)
    first, second = labeled[0].transaction, labeled[1].transaction
    distance = haversine_km(first.lat, first.lon, second.lat, second.lon)
    assert distance > 1000
    gap = second.timestamp - first.timestamp
    assert timedelta(minutes=10) <= gap <= timedelta(minutes=50)
    # First payment stays near home; second is at a known remote city.
    home_distance = haversine_km(account.home_lat, account.home_lon, first.lat, first.lon)
    assert home_distance < 50
    assert any(
        haversine_km(city.lat, city.lon, second.lat, second.lon) < 100 for city in REMOTE_CITIES
    )


def test_account_takeover_local_stays_near_home(account) -> None:
    import random

    labeled = inject_account_takeover_local(account, START, random.Random(8), _ids())
    assert len(labeled) == 2
    assert all(item.pattern == "account_takeover_local" for item in labeled)
    devices = {item.transaction.device_id for item in labeled}
    assert devices.isdisjoint(account.devices)
    for item in labeled:
        assert (
            haversine_km(
                account.home_lat, account.home_lon, item.transaction.lat, item.transaction.lon
            )
            < 50
        )
    assert labeled[1].transaction.amount >= account.spend_max * 5


def test_low_and_slow_shape(account) -> None:
    import random

    labeled = inject_low_and_slow(account, START, random.Random(9), _ids())
    assert 6 <= len(labeled) <= 10
    assert all(item.pattern == "low_and_slow" for item in labeled)
    span = labeled[-1].transaction.timestamp - labeled[0].transaction.timestamp
    assert timedelta(hours=3) <= span <= timedelta(hours=6)
    devices = {item.transaction.device_id for item in labeled}
    assert len(devices) == 1
    assert devices.isdisjoint(account.devices)
    known = {merchant.merchant_id for merchant in account.merchants}
    assert all(item.transaction.merchant_id not in known for item in labeled)
    for left, right in zip(labeled, labeled[1:], strict=False):
        gap = right.transaction.timestamp - left.transaction.timestamp
        assert gap >= timedelta(minutes=10)
    assert all(item.transaction.amount >= account.spend_max * 2 for item in labeled)


@pytest.mark.parametrize("pattern", PATTERNS)
def test_inject_pattern_dispatch(pattern, account) -> None:
    import random

    labeled = inject_pattern(
        pattern, account, START, random.Random(5), _ids(), episode_id="ep_test"
    )
    assert labeled
    assert all(
        item.pattern == pattern and item.is_fraud and item.episode_id == "ep_test"
        for item in labeled
    )
    assert labeled == sorted(labeled, key=lambda item: item.transaction.timestamp)


def test_fraud_ring_shares_devices_and_labels_the_ring() -> None:
    import random

    accounts = generate_accounts(12, seed=3)
    labeled = inject_fraud_ring(
        accounts,
        START,
        random.Random(4),
        _ids(),
        episode_id="ep_ring",
        ring_id="ring_test",
    )
    account_ids = {item.transaction.account_id for item in labeled}
    devices = {item.transaction.device_id for item in labeled}
    merchants = {item.transaction.merchant_id for item in labeled}
    assert 4 <= len(account_ids) <= 8
    assert 1 <= len(devices) <= 2
    assert all(device.startswith("dev_ring_ring_test_") for device in devices)
    assert 2 <= len(merchants) <= 3
    assert all(item.is_fraud and item.pattern == "fraud_ring" for item in labeled)
    assert all(item.episode_id == "ep_ring" and item.ring_id == "ring_test" for item in labeled)
    span = labeled[-1].transaction.timestamp - labeled[0].transaction.timestamp
    assert span <= timedelta(hours=5)
    assert all(8 <= float(item.transaction.amount) <= 60 for item in labeled)


def test_same_seed_same_fraud_events(account) -> None:
    import random
    from uuid import uuid5

    from simulator.generate import _NAMESPACE

    def factory(seed_offset: int):
        counter = 0

        def next_id():
            nonlocal counter
            counter += 1
            return uuid5(_NAMESPACE, f"test:{seed_offset}:{counter}")

        return next_id

    first = inject_burst(account, START, random.Random(9), factory(1))
    second = inject_burst(account, START, random.Random(9), factory(1))
    assert [item.transaction.model_dump() for item in first] == [
        item.transaction.model_dump() for item in second
    ]
