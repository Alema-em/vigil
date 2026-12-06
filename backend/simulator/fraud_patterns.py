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

FraudPattern = Literal["card_testing", "account_takeover", "burst", "impossible_travel"]

PATTERNS: tuple[FraudPattern, ...] = (
    "card_testing",
    "account_takeover",
    "burst",
    "impossible_travel",
)

_FRAUD_JITTER = 0.08


@dataclass(frozen=True, slots=True)
class LabeledTransaction:
    transaction: Transaction
    is_fraud: bool
    pattern: FraudPattern | None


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


def _label(tx: Transaction, pattern: FraudPattern) -> LabeledTransaction:
    return LabeledTransaction(transaction=tx, is_fraud=True, pattern=pattern)


def inject_card_testing(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
) -> list[LabeledTransaction]:
    """5 to 10 tiny payments within a minute, then one large payment."""
    tiny_count = rng.randint(5, 10)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = rng.choice(account.devices)
    labeled: list[LabeledTransaction] = []
    for _ in range(tiny_count):
        when = start + timedelta(seconds=rng.uniform(0, 55))
        amount = money(rng.uniform(0.01, 1.99))
        merchant = _merchant(rng, account)
        lat, lon = _jitter(rng, home, scale=0.02)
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
                "card_testing",
            )
        )
    large_when = start + timedelta(seconds=rng.uniform(56, 90))
    large_amount = money(float(account.spend_max) * rng.uniform(4, 12))
    merchant = _merchant(rng, account)
    lat, lon = _jitter(rng, home, scale=0.02)
    labeled.append(
        _label(
            _tx(
                account=account,
                when=large_when,
                amount=large_amount,
                merchant=merchant,
                device_id=device,
                lat=lat,
                lon=lon,
                next_id=next_id,
            ),
            "card_testing",
        )
    )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


def inject_account_takeover(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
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
        ),
    ]


def inject_burst(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
) -> list[LabeledTransaction]:
    """15 to 25 payments within 2 minutes at varied merchants."""
    count = rng.randint(15, 25)
    home = City(account.home_city, account.home_lat, account.home_lon, "UTC")
    device = rng.choice(account.devices)
    labeled: list[LabeledTransaction] = []
    for index in range(count):
        when = start + timedelta(seconds=rng.uniform(0, 120))
        # Round-robin through the pool so merchant variety is guaranteed.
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
            )
        )
    return sorted(labeled, key=lambda item: item.transaction.timestamp)


def inject_impossible_travel(
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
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
        ),
    ]


INJECTORS = {
    "card_testing": inject_card_testing,
    "account_takeover": inject_account_takeover,
    "burst": inject_burst,
    "impossible_travel": inject_impossible_travel,
}


def inject_pattern(
    pattern: FraudPattern,
    account: Account,
    start: datetime,
    rng: random.Random,
    next_id: IdFactory,
) -> list[LabeledTransaction]:
    return INJECTORS[pattern](account, start, rng, next_id)
