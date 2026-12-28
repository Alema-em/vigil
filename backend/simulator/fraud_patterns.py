"""Fraud pattern injectors that emit labeled transactions in simulated time."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.models import Transaction
from simulator.accounts import MERCHANT_POOL, Account, Merchant, clamp, money
from simulator.cities import REMOTE_CITIES, City

FraudPattern = Literal[
    "card_testing",
    "account_takeover",
    "account_takeover_local",
    "burst",
    "impossible_travel",
    "low_and_slow",
    "fraud_ring",
]

# Patterns used for coverage guarantees and random injection.
PATTERNS: tuple[FraudPattern, ...] = (
    "card_testing",
    "account_takeover",
    "account_takeover_local",
    "burst",
    "impossible_travel",
    "low_and_slow",
)

_FRAUD_JITTER = 0.08


@dataclass(frozen=True, slots=True)
class LabeledTransaction:
    transaction: Transaction
    is_fraud: bool
    pattern: FraudPattern | None
    episode_id: str | None = None
    ring_id: str | None = None


IdFactory = Callable[[], UUID]


def _jitter(rng: random.Random, city: City, scale: float = _FRAUD_JITTER) -> tuple[float, float]:
    lat = round(clamp(city.lat + rng.uniform(-scale, scale), -90, 90), 6)
    lon = round(clamp(city.lon + rng.uniform(-scale, scale), -180, 180), 6)
    return lat, lon


def _pick_remote(rng: random.Random, home: str) -> City:
    choices = [city for city in REMOTE_CITIES if city.name != home]
    return rng.choice(choices)


def _merchant(rng: random.Random, account: Account) -> Merchant:
    if account.merchants and rng.random() < 0.4:
        return rng.choice(account.merchants)
    return rng.choice(MERCHANT_POOL)


def _new_merchants(rng: random.Random, account: Account, count: int) -> list[Merchant]:
    known = {merchant.merchant_id for merchant in account.merchants}
    fresh = [merchant for merchant in MERCHANT_POOL if merchant.merchant_id not in known]
    if len(fresh) < count:
        fresh = list(MERCHANT_POOL)
    return [rng.choice(fresh) for _ in range(count)]


def _tx(
    *,
    account: Account,
    when: datetime,
    amount: Decimal,
    merchant: Merchant,
    device_id: str,
    lat: float,
    lon: float,
    next_id: IdFactory,
) -> Transaction:
    return Transaction(
        id=next_id(),
        card_id=account.card_id,
        account_id=account.account_id,
        merchant_id=merchant.merchant_id,
        merchant_category=merchant.category,
        amount=amount,
        currency="USD",
        lat=lat,
        lon=lon,
        device_id=device_id,
        timestamp=when.astimezone(UTC),
    )


def _label(
    tx: Transaction,
    pattern: FraudPattern,
    episode_id: str | None,
    ring_id: str | None = None,
) -> LabeledTransaction:
    return LabeledTransaction(
        transaction=tx,
        is_fraud=True,
        pattern=pattern,
        episode_id=episode_id,
        ring_id=ring_id,
    )


def inject_card_testing(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """5 to 10 tiny payments within a minute, then one large payment."""
    tiny_count = rng.randint(5, 10)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = rng.choice(account.devices)
    labeled: list[LabeledTransaction] = []
    for _ in range(tiny_count):
        when = start + timedelta(seconds=rng.uniform(0, 55))
        amount = money(rng.uniform(0.01, 1.99))
        lat, lon = _jitter(rng, home, scale=0.02)
        labeled.append(
            _label(
                _tx(
                    account=account,
                    when=when,
                    amount=amount,
                    merchant=_merchant(rng, account),
                    device_id=device,
                    lat=lat,
                    lon=lon,
                    next_id=next_id,
                ),
                "card_testing",
                episode_id,
            )
        )
    large_when = start + timedelta(seconds=rng.uniform(56, 90))
    large_amount = money(float(account.spend_max) * rng.uniform(4, 12))
    lat, lon = _jitter(rng, home, scale=0.02)
    labeled.append(
        _label(
            _tx(
                account=account,
                when=large_when,
                amount=large_amount,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat,
                lon=lon,
                next_id=next_id,
            ),
            "card_testing",
            episode_id,
        )
    )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


def inject_account_takeover(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """A new device near home, then a large purchase in a far-away city within minutes."""
    remote = _pick_remote(rng, account.home_city)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = f"dev_takeover_{account.account_id}_{rng.randint(1000, 9999)}"
    first_when = start
    second_when = start + timedelta(seconds=rng.uniform(60, 8 * 60))
    lat1, lon1 = _jitter(rng, home, scale=0.02)
    lat2, lon2 = _jitter(rng, remote)
    probe = money(rng.uniform(5, 40))
    large = money(float(account.spend_max) * rng.uniform(5, 15))
    return [
        _label(
            _tx(
                account=account,
                when=first_when,
                amount=probe,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat1,
                lon=lon1,
                next_id=next_id,
            ),
            "account_takeover",
            episode_id,
        ),
        _label(
            _tx(
                account=account,
                when=second_when,
                amount=large,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat2,
                lon=lon2,
                next_id=next_id,
            ),
            "account_takeover",
            episode_id,
        ),
    ]


def inject_account_takeover_local(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """New device near home, then a large home-city purchase. Geo cannot see this."""
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = f"dev_ato_local_{account.account_id}_{rng.randint(1000, 9999)}"
    first_when = start
    second_when = start + timedelta(seconds=rng.uniform(60, 8 * 60))
    probe = money(rng.uniform(5, 40))
    large = money(float(account.spend_max) * rng.uniform(5, 15))
    lat1, lon1 = _jitter(rng, home, scale=0.02)
    lat2, lon2 = _jitter(rng, home, scale=0.02)
    return [
        _label(
            _tx(
                account=account,
                when=first_when,
                amount=probe,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat1,
                lon=lon1,
                next_id=next_id,
            ),
            "account_takeover_local",
            episode_id,
        ),
        _label(
            _tx(
                account=account,
                when=second_when,
                amount=large,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat2,
                lon=lon2,
                next_id=next_id,
            ),
            "account_takeover_local",
            episode_id,
        ),
    ]


def inject_burst(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """15 to 25 payments within 2 minutes at varied merchants."""
    count = rng.randint(15, 25)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = rng.choice(account.devices)
    labeled: list[LabeledTransaction] = []
    for index in range(count):
        when = start + timedelta(seconds=rng.uniform(0, 120))
        merchant = MERCHANT_POOL[index % len(MERCHANT_POOL)]
        amount = money(rng.uniform(float(account.spend_min), float(account.spend_max) * 1.5))
        lat, lon = _jitter(rng, home, scale=0.03)
        labeled.append(
            _label(
                _tx(
                    account=account,
                    when=when,
                    amount=amount,
                    merchant=merchant,
                    device_id=device,
                    lat=lat,
                    lon=lon,
                    next_id=next_id,
                ),
                "burst",
                episode_id,
            )
        )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


def inject_impossible_travel(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """Two payments in cities thousands of km apart within an hour."""
    remote = _pick_remote(rng, account.home_city)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = rng.choice(account.devices)
    first_when = start
    second_when = start + timedelta(seconds=rng.uniform(10 * 60, 50 * 60))
    amount_a = money(rng.uniform(float(account.spend_min), float(account.spend_max)))
    amount_b = money(rng.uniform(float(account.spend_min), float(account.spend_max)))
    lat1, lon1 = _jitter(rng, home, scale=0.02)
    lat2, lon2 = _jitter(rng, remote)
    return [
        _label(
            _tx(
                account=account,
                when=first_when,
                amount=amount_a,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat1,
                lon=lon1,
                next_id=next_id,
            ),
            "impossible_travel",
            episode_id,
        ),
        _label(
            _tx(
                account=account,
                when=second_when,
                amount=amount_b,
                merchant=_merchant(rng, account),
                device_id=device,
                lat=lat2,
                lon=lon2,
                next_id=next_id,
            ),
            "impossible_travel",
            episode_id,
        ),
    ]


def inject_low_and_slow(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    """6 to 10 payments over 3 to 6 hours: elevated amounts, new merchants, new device.

    Spaced far enough that the velocity window cannot see the burst.
    """
    count = rng.randint(6, 10)
    span_seconds = rng.uniform(3 * 3600, 6 * 3600)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = f"dev_slow_{account.account_id}_{rng.randint(1000, 9999)}"
    merchants = _new_merchants(rng, account, count)
    # Even spacing with light jitter keeps gaps well above the 120 s velocity window.
    step = span_seconds / max(count - 1, 1)
    labeled: list[LabeledTransaction] = []
    for index in range(count):
        jitter = rng.uniform(-step * 0.1, step * 0.1) if index not in (0, count - 1) else 0.0
        when = start + timedelta(seconds=max(0.0, index * step + jitter))
        amount = money(float(account.spend_max) * rng.uniform(2.0, 4.0))
        lat, lon = _jitter(rng, home, scale=0.03)
        labeled.append(
            _label(
                _tx(
                    account=account,
                    when=when,
                    amount=amount,
                    merchant=merchants[index],
                    device_id=device,
                    lat=lat,
                    lon=lon,
                    next_id=next_id,
                ),
                "low_and_slow",
                episode_id,
            )
        )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


def inject_fraud_ring(
    accounts: list[Account],
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
    ring_id: str | None = None,
) -> list[LabeledTransaction]:
    """4 to 8 accounts share one or two devices and buy at a few shared merchants.

    Purchases stay small to medium and stretch over a few hours so a single
    account does not look like a velocity burst.
    """
    if len(accounts) < 4:
        raise ValueError("a fraud ring needs at least 4 accounts")
    size = rng.randint(4, min(8, len(accounts)))
    members = rng.sample(accounts, size)
    device_count = rng.randint(1, 2)
    ring_key = ring_id or episode_id or "ring"
    devices = tuple(f"dev_ring_{ring_key}_{slot}" for slot in range(device_count))
    merchant_count = rng.randint(2, 3)
    merchants = rng.sample(list(MERCHANT_POOL), merchant_count)
    span_seconds = rng.uniform(2 * 3600, 5 * 3600)
    labeled: list[LabeledTransaction] = []
    for account in members:
        payment_count = rng.randint(1, 2)
        home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
        for _ in range(payment_count):
            when = start + timedelta(seconds=rng.uniform(0, span_seconds))
            amount = money(rng.uniform(8.0, min(60.0, float(account.spend_max) + 10.0)))
            lat, lon = _jitter(rng, home, scale=0.03)
            labeled.append(
                _label(
                    _tx(
                        account=account,
                        when=when,
                        amount=amount,
                        merchant=rng.choice(merchants),
                        device_id=rng.choice(devices),
                        lat=lat,
                        lon=lon,
                        next_id=next_id,
                    ),
                    "fraud_ring",
                    episode_id,
                    ring_id,
                )
            )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


INJECTORS = {
    "card_testing": inject_card_testing,
    "account_takeover": inject_account_takeover,
    "account_takeover_local": inject_account_takeover_local,
    "burst": inject_burst,
    "impossible_travel": inject_impossible_travel,
    "low_and_slow": inject_low_and_slow,
}


def inject_pattern(
    pattern: FraudPattern,
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
    *,
    episode_id: str | None = None,
) -> list[LabeledTransaction]:
    return INJECTORS[pattern](account, start, rng, next_id, episode_id=episode_id)
