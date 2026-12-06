"""Stream realistic normal card traffic to POST /transactions.

Each account has a home city, a spend range, 3 to 8 usual merchants and 1 to 2
devices. --seed fixes the account profiles and the sampling sequence. Transaction
ids are random so the same seed can be inserted more than once.

Usage:
    python -m simulator.generate --rate 5 --accounts 50 --duration 30 --seed 42
"""

import argparse
import asyncio
import math
import random
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import httpx

from app.models import Transaction

# Local jitter around a home city. 0.05 degrees is roughly 5 km.
_JITTER_DEGREES = 0.05

CITIES: tuple[tuple[str, float, float], ...] = (
    ("New York", 40.7128, -74.0060),
    ("Los Angeles", 34.0522, -118.2437),
    ("Chicago", 41.8781, -87.6298),
    ("Houston", 29.7604, -95.3698),
    ("Phoenix", 33.4484, -112.0740),
    ("Philadelphia", 39.9526, -75.1652),
    ("San Antonio", 29.4241, -98.4936),
    ("San Diego", 32.7157, -117.1611),
    ("Dallas", 32.7767, -96.7970),
    ("San Jose", 37.3382, -121.8863),
    ("Austin", 30.2672, -97.7431),
    ("Seattle", 47.6062, -122.3321),
    ("Denver", 39.7392, -104.9903),
    ("Miami", 25.7617, -80.1918),
    ("Boston", 42.3601, -71.0589),
    ("Atlanta", 33.7490, -84.3880),
)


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


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    card_id: str
    home_city: str
    home_lat: float
    home_lon: float
    spend_min: Decimal
    spend_max: Decimal
    merchants: tuple[Merchant, ...]
    devices: tuple[str, ...]


def _money(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def generate_accounts(count: int, seed: int) -> list[Account]:
    """Build `count` accounts. The same seed always returns the same profiles."""
    if count < 1:
        raise ValueError("accounts must be at least 1")
    rng = random.Random(seed)
    accounts: list[Account] = []
    for index in range(count):
        city, lat, lon = rng.choice(CITIES)
        spend_min = _money(rng.uniform(5, 40))
        spend_max = _money(float(spend_min) + rng.uniform(25, 200))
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
                home_city=city,
                home_lat=lat,
                home_lon=lon,
                spend_min=spend_min,
                spend_max=spend_max,
                merchants=merchants,
                devices=devices,
            )
        )
    return accounts


def _sample_amount(rng: random.Random, low: Decimal, high: Decimal) -> Decimal:
    low_f = float(low)
    high_f = float(high)
    if high_f <= low_f:
        return low
    drawn = math.exp(rng.uniform(math.log(low_f), math.log(high_f)))
    amount = _money(drawn)
    if amount < low:
        return low
    if amount > high:
        return high
    return amount


def _clamp(value: float, lower: float, upper: float) -> float:
    return min(max(value, lower), upper)


def build_transaction(
    account: Account,
    rng: random.Random,
    *,
    when: datetime | None = None,
) -> Transaction:
    """One normal purchase: a usual merchant, a known device, near home."""
    merchant = rng.choice(account.merchants)
    device_id = rng.choice(account.devices)
    amount = _sample_amount(rng, account.spend_min, account.spend_max)
    lat = round(
        _clamp(account.home_lat + rng.uniform(-_JITTER_DEGREES, _JITTER_DEGREES), -90, 90),
        6,
    )
    lon = round(
        _clamp(account.home_lon + rng.uniform(-_JITTER_DEGREES, _JITTER_DEGREES), -180, 180),
        6,
    )
    timestamp = when if when is not None else datetime.now(UTC)
    return Transaction(
        id=uuid4(),
        card_id=account.card_id,
        account_id=account.account_id,
        merchant_id=merchant.merchant_id,
        merchant_category=merchant.category,
        amount=amount,
        currency="USD",
        lat=lat,
        lon=lon,
        device_id=device_id,
        timestamp=timestamp,
    )


async def wait_until_healthy(
    client: httpx.AsyncClient,
    url: str,
    *,
    deadline_seconds: float = 30,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> None:
    pause = sleep or asyncio.sleep
    deadline = time.perf_counter() + deadline_seconds
    last_error = "no response"
    base = url.rstrip("/")
    while time.perf_counter() < deadline:
        try:
            response = await client.get(f"{base}/health")
            if response.status_code == 200:
                return
            last_error = f"status {response.status_code}"
        except httpx.HTTPError as exc:
            last_error = str(exc)
        await pause(0.5)
    raise RuntimeError(f"API at {base} did not become healthy: {last_error}")


async def stream_transactions(
    accounts: Sequence[Account],
    *,
    seed: int,
    rate: float,
    duration: float,
    url: str,
    client: httpx.AsyncClient,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> int:
    """POST transactions at `rate` per second until `duration` seconds have passed.

    The first transaction is sent immediately. Later ones are spaced by 1/rate.
    Returns the number stored.
    """
    if rate <= 0:
        raise ValueError("rate must be positive")
    if duration <= 0:
        raise ValueError("duration must be positive")
    if not accounts:
        raise ValueError("accounts must not be empty")

    now = clock or time.perf_counter
    pause = sleep or asyncio.sleep
    rng = random.Random(seed)
    interval = 1.0 / rate
    started = now()
    deadline = started + duration
    next_tick = started
    sent = 0
    endpoint = f"{url.rstrip('/')}/transactions"

    while next_tick < deadline:
        delay = next_tick - now()
        if delay > 0:
            await pause(delay)
        account = rng.choice(list(accounts))
        transaction = build_transaction(account, rng)
        response = await client.post(endpoint, json=transaction.model_dump(mode="json"))
        if response.status_code != 201:
            detail = response.text.strip() or f"status {response.status_code}"
            raise RuntimeError(f"POST /transactions failed: {detail}")
        sent += 1
        next_tick += interval
    return sent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stream normal card traffic to Vigil")
    parser.add_argument("--rate", type=float, default=5, help="transactions per second")
    parser.add_argument("--accounts", type=int, default=20, help="number of simulated accounts")
    parser.add_argument("--duration", type=float, default=10, help="how long to stream, in seconds")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for a reproducible pattern")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="API base URL")
    args = parser.parse_args(argv)
    if args.rate <= 0:
        parser.error("--rate must be positive")
    if args.accounts < 1:
        parser.error("--accounts must be at least 1")
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("--duration must be positive")
    return args


async def _run(args: argparse.Namespace) -> int:
    accounts = generate_accounts(args.accounts, args.seed)
    timeout = httpx.Timeout(10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        await wait_until_healthy(client, args.url)
        print(
            f"streaming {args.accounts} accounts at {args.rate} tx/s "
            f"for {args.duration}s (seed {args.seed})",
            file=sys.stderr,
        )
        return await stream_transactions(
            accounts,
            seed=args.seed,
            rate=args.rate,
            duration=args.duration,
            url=args.url,
            client=client,
        )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        sent = asyncio.run(_run(args))
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        print(f"simulator failed: {exc}", file=sys.stderr)
        return 1
    print(f"sent {sent} transactions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
