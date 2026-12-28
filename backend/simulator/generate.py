"""Event-time transaction simulator with optional fraud injection.

Each account generates normal payments as a daytime-weighted Poisson process
(about 2 to 6 per day). A global priority queue merges every account's events by
simulated timestamp so each card is always posted in order. --seed fixes the
accounts, the event schedule, the timestamps and the transaction ids.

Usage:
    python -m simulator.generate --accounts 50 --days 7 --rate 200 --seed 42
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

import httpx

from simulator.accounts import Account, build_transaction, generate_accounts
from simulator.fraud_patterns import (
    PATTERNS,
    FraudPattern,
    LabeledTransaction,
    inject_fraud_ring,
    inject_pattern,
)

# Re-export for older tests and external callers.
__all__ = [
    "Account",
    "build_transaction",
    "generate_accounts",
    "main",
    "parse_args",
    "plan_simulation",
    "stream_labeled",
]

_NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
# Normal payments on one card stay at least this far apart so the velocity window
# (5 payments / 120 s) is never tripped by legitimate traffic.
_MIN_NORMAL_GAP = timedelta(minutes=45)
_DAYTIME_HOURS = (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21)
_EVENING_HOURS = (22, 23, 0, 1, 6, 7)
_NIGHT_HOURS = (2, 3, 4, 5)


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth's algorithm. Fine for λ up to about 6."""
    if lam <= 0:
        return 0
    limit = math.exp(-lam)
    count = 0
    product = 1.0
    while True:
        product *= rng.random()
        if product <= limit:
            return count
        count += 1


def _sample_local_time(rng: random.Random, day: date, timezone: str) -> datetime:
    """Pick a clock time on `day` with more mass during daytime in the home city."""
    roll = rng.random()
    if roll < 0.85:
        hour = rng.choice(_DAYTIME_HOURS)
    elif roll < 0.97:
        hour = rng.choice(_EVENING_HOURS)
    else:
        hour = rng.choice(_NIGHT_HOURS)
    minute = rng.randint(0, 59)
    second = rng.randint(0, 59)
    local = datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ZoneInfo(timezone))
    return local.astimezone(UTC)


def _enforce_min_gap(times: list[datetime], gap: timedelta) -> list[datetime]:
    """Drop candidates that would sit closer than `gap` to an earlier kept time."""
    if not times:
        return []
    ordered = sorted(times)
    kept = [ordered[0]]
    for stamp in ordered[1:]:
        if stamp - kept[-1] >= gap:
            kept.append(stamp)
    return kept


def _id_factory(seed: int) -> Callable[[], UUID]:
    counter = 0

    def next_id() -> UUID:
        nonlocal counter
        counter += 1
        return uuid5(_NAMESPACE, f"vigil:{seed}:{counter}")

    return next_id


def _normal_times(
    account: Account,
    start: datetime,
    days: int,
    rng: random.Random,
) -> list[datetime]:
    """Poisson arrivals per calendar day in the account's home time zone."""
    local_tz = ZoneInfo(account.home_timezone)
    local_start = start.astimezone(local_tz)
    candidates: list[datetime] = []
    for day_offset in range(days):
        day = (local_start + timedelta(days=day_offset)).date()
        for _ in range(_poisson(rng, account.daily_rate)):
            stamp = _sample_local_time(rng, day, account.home_timezone)
            if start <= stamp < start + timedelta(days=days):
                candidates.append(stamp)
    return _enforce_min_gap(candidates, _MIN_NORMAL_GAP)


def _fraud_episodes(
    accounts: Sequence[Account],
    start: datetime,
    days: int,
    fraud_rate: float,
    rng: random.Random,
    *,
    min_per_pattern: int = 0,
) -> list[tuple[Account, datetime, FraudPattern]]:
    """About `fraud_rate` of accounts per day get one injected pattern.

    When there are enough episodes, every pattern appears at least once (and at
    least `min_per_pattern` times when that is set) so evaluation is not starved.
    account_takeover and account_takeover_local are separate patterns and are
    sampled evenly, so the ATO family splits roughly 50/50.
    """
    expected = len(accounts) * days * fraud_rate
    count = int(expected)
    if rng.random() < (expected - count):
        count += 1
    if min_per_pattern > 0:
        count = max(count, min_per_pattern * len(PATTERNS))
    episodes: list[tuple[Account, datetime, FraudPattern]] = []
    if count == 0 or not accounts:
        return episodes

    # Keep fraud away from the very start/end so tails stay inside the window and
    # most accounts already have a normal payment for geo to compare against.
    earliest = 3600.0
    latest = max(days * 86400 - 3600, earliest + 1)

    def _episode(pattern: FraudPattern) -> tuple[Account, datetime, FraudPattern]:
        account = rng.choice(list(accounts))
        when = start + timedelta(seconds=rng.uniform(earliest, latest))
        return account, when, pattern

    patterns = list(PATTERNS)
    guaranteed = min_per_pattern if min_per_pattern > 0 else (1 if count >= len(patterns) else 0)
    if guaranteed > 0:
        for pattern in patterns:
            for _ in range(guaranteed):
                episodes.append(_episode(pattern))
        for _ in range(max(0, count - len(episodes))):
            episodes.append(_episode(rng.choice(patterns)))
    else:
        rng.shuffle(patterns)
        for pattern in patterns[:count]:
            episodes.append(_episode(pattern))
    return episodes


def _ring_episodes(
    accounts: Sequence[Account],
    start: datetime,
    days: int,
    fraud_rate: float,
    rng: random.Random,
    *,
    min_per_pattern: int = 0,
    other_episodes: int = 0,
) -> list[tuple[datetime, str]]:
    """A modest share of fraud is a ring, never the majority of episodes."""
    if len(accounts) < 4 or (fraud_rate <= 0 and min_per_pattern <= 0):
        return []
    expected = max(other_episodes, 1) * 0.12
    count = int(expected)
    if rng.random() < (expected - count):
        count += 1
    if min_per_pattern > 0:
        count = max(count, max(4, min_per_pattern // 4))
    if count == 0:
        return []
    earliest = 3600.0
    latest = max(days * 86400 - 6 * 3600, earliest + 1)
    rings: list[tuple[datetime, str]] = []
    for index in range(count):
        when = start + timedelta(seconds=rng.uniform(earliest, latest))
        rings.append((when, f"ring_{index + 1:04d}"))
    return rings


def plan_simulation(
    *,
    accounts: int,
    days: int,
    seed: int,
    fraud_rate: float = 0.01,
    start: datetime | None = None,
    min_per_pattern: int = 0,
) -> list[LabeledTransaction]:
    """Build the full labeled event list. Same seed → same accounts, events, timestamps, ids."""
    if accounts < 1:
        raise ValueError("accounts must be at least 1")
    if days < 1:
        raise ValueError("days must be at least 1")
    if fraud_rate < 0:
        raise ValueError("fraud_rate must not be negative")
    if min_per_pattern < 0:
        raise ValueError("min_per_pattern must not be negative")

    window_start = start if start is not None else datetime.now(UTC) - timedelta(days=days)
    if window_start.tzinfo is None:
        raise ValueError("start must be timezone-aware")
    window_start = window_start.astimezone(UTC)
    window_end = window_start + timedelta(days=days)

    profile_rng = random.Random(seed)
    schedule_rng = random.Random(seed + 1)
    fraud_rng = random.Random(seed + 2)
    build_rng = random.Random(seed + 3)
    next_id = _id_factory(seed)

    account_list = generate_accounts(accounts, seed)
    _ = profile_rng.random()

    labeled: list[LabeledTransaction] = []
    for account in account_list:
        for when in _normal_times(account, window_start, days, schedule_rng):
            tx = build_transaction(account, build_rng, when=when, tx_id=next_id())
            labeled.append(
                LabeledTransaction(transaction=tx, is_fraud=False, pattern=None, episode_id=None)
            )

    episode_counter = 0
    for account, when, pattern in _fraud_episodes(
        account_list,
        window_start,
        days,
        fraud_rate,
        fraud_rng,
        min_per_pattern=min_per_pattern,
    ):
        if when >= window_end:
            continue
        episode_counter += 1
        episode_id = f"ep_{seed}_{episode_counter:05d}"
        labeled.extend(
            inject_pattern(pattern, account, when, fraud_rng, next_id, episode_id=episode_id)
        )

    other_episodes = episode_counter
    for when, ring_key in _ring_episodes(
        account_list,
        window_start,
        days,
        fraud_rate,
        fraud_rng,
        min_per_pattern=min_per_pattern,
        other_episodes=other_episodes,
    ):
        if when >= window_end:
            continue
        episode_counter += 1
        episode_id = f"ep_{seed}_{episode_counter:05d}"
        ring_id = f"{ring_key}_{seed}"
        labeled.extend(
            inject_fraud_ring(
                account_list,
                when,
                fraud_rng,
                next_id,
                episode_id=episode_id,
                ring_id=ring_id,
            )
        )

    labeled = [item for item in labeled if window_start <= item.transaction.timestamp < window_end]
    labeled.sort(
        key=lambda item: (
            item.transaction.timestamp,
            item.transaction.card_id,
            str(item.transaction.id),
        )
    )
    return labeled


def write_labels(path: Path, events: Sequence[LabeledTransaction]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for item in events:
            handle.write(
                json.dumps(
                    {
                        "tx_id": str(item.transaction.id),
                        "is_fraud": item.is_fraud,
                        "pattern": item.pattern,
                        "episode_id": item.episode_id,
                        "ring_id": item.ring_id,
                    }
                )
                + "\n"
            )


async def wait_until_healthy(
    client: httpx.AsyncClient,
    url: str,
    *,
    deadline_seconds: float = 60,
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


async def stream_labeled(
    events: Sequence[LabeledTransaction],
    *,
    rate: float,
    url: str,
    client: httpx.AsyncClient,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> int:
    """POST events in event-time order. `rate` caps wall-clock posts per second (0 = unlimited)."""
    if rate < 0:
        raise ValueError("rate must not be negative")
    now = clock or time.perf_counter
    pause = sleep or asyncio.sleep
    interval = 0.0 if rate == 0 else 1.0 / rate
    next_tick = now()
    endpoint = f"{url.rstrip('/')}/transactions"
    sent = 0
    for item in events:
        if interval > 0:
            delay = next_tick - now()
            if delay > 0:
                await pause(delay)
            next_tick += interval
        response = await client.post(endpoint, json=item.transaction.model_dump(mode="json"))
        if response.status_code != 201:
            detail = response.text.strip() or f"status {response.status_code}"
            raise RuntimeError(f"POST /transactions failed: {detail}")
        sent += 1
    return sent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Stream event-time card traffic (with optional fraud) to Vigil"
    )
    parser.add_argument("--accounts", type=int, default=50, help="number of simulated accounts")
    parser.add_argument("--days", type=int, default=30, help="simulated days of traffic")
    parser.add_argument(
        "--rate",
        type=float,
        default=200,
        help="max wall-clock posts per second (0 = as fast as the API answers)",
    )
    parser.add_argument(
        "--start",
        default=None,
        help="ISO start of the simulated window (default: now minus --days)",
    )
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for a reproducible run")
    parser.add_argument(
        "--fraud-rate",
        type=float,
        default=0.01,
        help="expected fraud episodes per account per day",
    )
    parser.add_argument(
        "--min-per-pattern",
        type=int,
        default=0,
        help="raise episode count so each pattern has at least this many episodes",
    )
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="API base URL")
    parser.add_argument(
        "--labels",
        default="data/labels.jsonl",
        help="JSONL path for ground-truth labels",
    )
    args = parser.parse_args(argv)
    if args.accounts < 1:
        parser.error("--accounts must be at least 1")
    if args.days < 1:
        parser.error("--days must be at least 1")
    if args.rate < 0 or not math.isfinite(args.rate):
        parser.error("--rate must be non-negative")
    if args.fraud_rate < 0 or not math.isfinite(args.fraud_rate):
        parser.error("--fraud-rate must be non-negative")
    if args.min_per_pattern < 0:
        parser.error("--min-per-pattern must not be negative")
    if args.start is not None:
        try:
            parsed = datetime.fromisoformat(args.start)
        except ValueError:
            parser.error("--start must be an ISO-8601 timestamp")
        if parsed.tzinfo is None:
            parser.error("--start must be timezone-aware")
        args.start = parsed
    return args


async def _run(args: argparse.Namespace) -> int:
    events = plan_simulation(
        accounts=args.accounts,
        days=args.days,
        seed=args.seed,
        fraud_rate=args.fraud_rate,
        start=args.start,
        min_per_pattern=args.min_per_pattern,
    )
    labels_path = Path(args.labels)
    write_labels(labels_path, events)
    fraud_count = sum(1 for item in events if item.is_fraud)
    print(
        f"planned {len(events)} transactions "
        f"({fraud_count} fraud) over {args.days}d / {args.accounts} accounts "
        f"(seed {args.seed}); labels → {labels_path}",
        file=sys.stderr,
    )
    timeout = httpx.Timeout(30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        await wait_until_healthy(client, args.url)
        return await stream_labeled(events, rate=args.rate, url=args.url, client=client)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        sent = asyncio.run(_run(args))
    except (httpx.HTTPError, RuntimeError, ValueError, OSError) as exc:
        print(f"simulator failed: {exc}", file=sys.stderr)
        return 1
    print(f"sent {sent} transactions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
