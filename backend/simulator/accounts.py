"""Simulated card accounts and normal purchase builders."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.models import Transaction
from simulator.cities import CITIES, City


@dataclass(frozen=True, slots=True)
class Merchant:
    merchant_id: str
    category: str


MERCHANT_POOL: tuple[Merchant, ...] = (
    Merchant("northline_coffee", "coffee"),
    Merchant("harbor_grocery", "grocery"),
    Merchant("red_elm_pharmacy", "pharmacy"),
    Merchant("kindling_books", "books"),
    Merchant("metro_transit", "transit"),
    Merchant("pine_street_diner", "restaurant"),
    Merchant("brightline_fuel", "fuel"),
    Merchant("cobalt_electronics", "electronics"),
    Merchant("lumen_cinema", "entertainment"),
    Merchant("westwind_apparel", "clothing"),
    Merchant("anchor_hardware", "hardware"),
    Merchant("fieldstone_market", "grocery"),
    Merchant("copper_kettle", "restaurant"),
    Merchant("summit_pharmacy", "pharmacy"),
    Merchant("nightowl_convenience", "convenience"),
    Merchant("blueheron_hotels", "lodging"),
    Merchant("parcel_hub", "shipping"),
    Merchant("oak_and_rye", "restaurant"),
    Merchant("civic_parking", "parking"),
    Merchant("fresh_current", "utilities"),
    Merchant("marlowe_beauty", "personal_care"),
    Merchant("trackside_sporting", "sporting"),
    Merchant("paper_lantern", "gifts"),
    Merchant("lowertown_bakery", "bakery"),
)

# Local jitter around a home city. 0.05 degrees is roughly 5 km.
_JITTER_DEGREES = 0.05


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    card_id: str
    home_city: str
    home_lat: float
    home_lon: float
    home_timezone: str
    spend_min: Decimal
    spend_max: Decimal
    merchants: tuple[Merchant, ...]
    devices: tuple[str, ...]
    daily_rate: float


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def clamp(value: float, lower: float, upper: float) -> float:
    return min(max(value, lower), upper)


def generate_accounts(count: int, seed: int) -> list[Account]:
    """Build `count` accounts. The same seed always returns the same profiles."""
    if count < 1:
        raise ValueError("accounts must be at least 1")
    rng = random.Random(seed)
    accounts: list[Account] = []
    for index in range(count):
        city: City = rng.choice(CITIES)
        spend_min = money(rng.uniform(5, 40))
        spend_max = money(float(spend_min) + rng.uniform(25, 200))
        merchant_count = rng.randint(3, 8)
        merchants = tuple(
            sorted(rng.sample(MERCHANT_POOL, merchant_count), key=lambda item: item.merchant_id)
        )
        device_count = rng.randint(1, 2)
        devices = tuple(f"dev_{index:05d}_{slot}" for slot in range(device_count))
        accounts.append(
            Account(
                account_id=f"acc_{index:05d}",
                card_id=f"card_{index:05d}",
                home_city=city.name,
                home_lat=city.lat,
                home_lon=city.lon,
                home_timezone=city.timezone,
                spend_min=spend_min,
                spend_max=spend_max,
                merchants=merchants,
                devices=devices,
                daily_rate=rng.uniform(2.0, 6.0),
            )
        )
    return _share_benign_devices(accounts, rng)


def _share_benign_devices(accounts: list[Account], rng: random.Random) -> list[Account]:
    """Give some normal accounts a shared household device.

    Pairs share a tablet and stay under the shared-device limit of 3. A few
    households of four sit above that limit so the rule is not perfect on
    legitimate traffic.
    """
    if len(accounts) < 2:
        return accounts
    updated = list(accounts)
    unused = list(range(len(updated)))
    rng.shuffle(unused)

    pair_count = max(1, len(updated) // 25)
    for index in range(pair_count):
        if len(unused) < 2:
            break
        left = unused.pop()
        right = unused.pop()
        device = f"dev_family_{index:03d}"
        updated[left] = replace(updated[left], devices=updated[left].devices + (device,))
        updated[right] = replace(updated[right], devices=updated[right].devices + (device,))

    house_count = 1 if len(updated) >= 40 else 0
    if len(updated) >= 120:
        house_count = 2
    for index in range(house_count):
        if len(unused) < 4:
            break
        members = [unused.pop() for _ in range(4)]
        device = f"dev_house_{index:03d}"
        for member in members:
            updated[member] = replace(updated[member], devices=updated[member].devices + (device,))
    return updated


def sample_amount(rng: random.Random, low: Decimal, high: Decimal) -> Decimal:
    low_f = float(low)
    high_f = float(high)
    if high_f <= low_f:
        return low
    drawn = math.exp(rng.uniform(math.log(low_f), math.log(high_f)))
    amount = money(drawn)
    if amount < low:
        return low
    if amount > high:
        return high
    return amount


def build_transaction(
    account: Account,
    rng: random.Random,
    *,
    when: datetime,
    tx_id: UUID,
) -> Transaction:
    """One normal purchase: a usual merchant, a known device, near home."""
    merchant = rng.choice(account.merchants)
    device_id = rng.choice(account.devices)
    amount = sample_amount(rng, account.spend_min, account.spend_max)
    lat = round(
        clamp(account.home_lat + rng.uniform(-_JITTER_DEGREES, _JITTER_DEGREES), -90, 90),
        6,
    )
    lon = round(
        clamp(account.home_lon + rng.uniform(-_JITTER_DEGREES, _JITTER_DEGREES), -180, 180),
        6,
    )
    return Transaction(
        id=tx_id,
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
