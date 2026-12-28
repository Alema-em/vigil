"""Event-time simulator: accounts, ordering, determinism, velocity-safe normals."""

import json
import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.models import Transaction
from simulator.accounts import build_transaction, generate_accounts
from simulator.generate import (
    main,
    parse_args,
    plan_simulation,
    stream_labeled,
    write_labels,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_same_seed_builds_the_same_accounts() -> None:
    assert generate_accounts(12, seed=7) == generate_accounts(12, seed=7)


def test_different_seeds_change_the_profile() -> None:
    assert generate_accounts(12, seed=1) != generate_accounts(12, seed=2)


def test_rejects_zero_accounts() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        generate_accounts(0, seed=1)


@pytest.mark.parametrize("seed", range(10))
def test_each_account_matches_the_normal_profile(seed: int) -> None:
    accounts = generate_accounts(6, seed)
    assert len(accounts) == 6
    for index, account in enumerate(accounts):
        assert account.account_id == f"acc_{index:05d}"
        assert account.card_id == f"card_{index:05d}"
        assert account.home_city
        assert account.home_timezone
        assert 2.0 <= account.daily_rate <= 6.0
        assert account.spend_min > 0
        assert account.spend_max > account.spend_min
        assert 3 <= len(account.merchants) <= 8
        assert 1 <= len(account.devices) <= 3


def test_transactions_stay_inside_the_account_profile() -> None:
    account = generate_accounts(1, seed=4)[0]
    rng = random.Random(99)
    when = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    from uuid import uuid4

    for _ in range(40):
        transaction = build_transaction(account, rng, when=when, tx_id=uuid4())
        assert transaction.account_id == account.account_id
        assert transaction.card_id == account.card_id
        assert account.spend_min <= transaction.amount <= account.spend_max
        assert abs(transaction.lat - account.home_lat) <= 0.050001
        assert abs(transaction.lon - account.home_lon) <= 0.050001


def test_same_seed_plans_identical_events_and_timestamps() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    first = plan_simulation(accounts=20, days=5, seed=42, fraud_rate=0.02, start=start)
    second = plan_simulation(accounts=20, days=5, seed=42, fraud_rate=0.02, start=start)
    assert len(first) == len(second)
    assert [item.transaction.model_dump() for item in first] == [
        item.transaction.model_dump() for item in second
    ]
    assert [(item.is_fraud, item.pattern) for item in first] == [
        (item.is_fraud, item.pattern) for item in second
    ]


def test_different_seeds_change_the_plan() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    a = plan_simulation(accounts=10, days=3, seed=1, start=start)
    b = plan_simulation(accounts=10, days=3, seed=2, start=start)
    assert [item.transaction.id for item in a] != [item.transaction.id for item in b]


def test_events_are_globally_ordered_and_each_card_is_in_order() -> None:
    start = datetime(2026, 2, 1, tzinfo=UTC)
    events = plan_simulation(accounts=30, days=7, seed=7, fraud_rate=0.05, start=start)
    timestamps = [item.transaction.timestamp for item in events]
    assert timestamps == sorted(timestamps)
    by_card: dict[str, list[datetime]] = defaultdict(list)
    for item in events:
        by_card[item.transaction.card_id].append(item.transaction.timestamp)
    for stamps in by_card.values():
        assert stamps == sorted(stamps)


def test_normal_gaps_keep_velocity_window_clear() -> None:
    """Legitimate traffic must not put more than 2 payments in any 10 minutes."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(accounts=40, days=14, seed=99, fraud_rate=0.0, start=start)
    assert events
    assert all(not item.is_fraud for item in events)
    by_card: dict[str, list[datetime]] = defaultdict(list)
    for item in events:
        by_card[item.transaction.card_id].append(item.transaction.timestamp)
    for stamps in by_card.values():
        for index, stamp in enumerate(stamps):
            window = [other for other in stamps if stamp <= other < stamp + timedelta(minutes=10)]
            assert len(window) <= 2
            if index > 0:
                assert stamp - stamps[index - 1] >= timedelta(minutes=45)


def test_normal_traffic_never_trips_default_velocity_count() -> None:
    """No card reaches 6 payments inside any 120 s window of normal traffic."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(accounts=50, days=10, seed=3, fraud_rate=0.0, start=start)
    by_card: dict[str, list[datetime]] = defaultdict(list)
    for item in events:
        by_card[item.transaction.card_id].append(item.transaction.timestamp)
    for stamps in by_card.values():
        for stamp in stamps:
            in_window = [
                other for other in stamps if stamp - timedelta(seconds=120) < other <= stamp
            ]
            assert len(in_window) <= 5


def test_fraud_rate_injects_labeled_patterns() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(accounts=40, days=10, seed=5, fraud_rate=0.05, start=start)
    fraud = [item for item in events if item.is_fraud]
    assert fraud
    patterns = {item.pattern for item in fraud}
    assert patterns <= {
        "card_testing",
        "account_takeover",
        "account_takeover_local",
        "burst",
        "impossible_travel",
        "low_and_slow",
        "fraud_ring",
    }
    normals = [item for item in events if not item.is_fraud]
    assert normals
    assert all(item.pattern is None for item in normals)


def test_enough_episodes_cover_every_pattern() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(
        accounts=50, days=7, seed=42, fraud_rate=0.05, start=start, min_per_pattern=1
    )
    patterns = {item.pattern for item in events if item.is_fraud}
    assert patterns == {
        "card_testing",
        "account_takeover",
        "account_takeover_local",
        "burst",
        "impossible_travel",
        "low_and_slow",
        "fraud_ring",
    }


def test_normal_accounts_sometimes_share_a_device() -> None:
    accounts = generate_accounts(50, seed=7)
    owners: dict[str, set[str]] = defaultdict(set)
    for account in accounts:
        for device in account.devices:
            owners[device].add(account.account_id)
    shared = {device: users for device, users in owners.items() if len(users) >= 2}
    assert shared
    assert any(len(users) == 2 for users in shared.values())
    assert any(device.startswith("dev_family_") for device in shared)
    assert any(len(users) >= 4 for users in shared.values())


def test_rings_are_a_minority_of_fraud_episodes() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(
        accounts=40, days=10, seed=5, fraud_rate=0.05, start=start, min_per_pattern=2
    )
    episodes = {
        item.episode_id: item.pattern
        for item in events
        if item.is_fraud and item.episode_id and item.pattern
    }
    ring_episodes = [pattern for pattern in episodes.values() if pattern == "fraud_ring"]
    assert ring_episodes
    assert len(ring_episodes) < len(episodes) / 2


def test_min_per_pattern_raises_episode_count() -> None:
    from collections import Counter

    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(
        accounts=20, days=5, seed=1, fraud_rate=0.01, start=start, min_per_pattern=3
    )
    ep_patterns = {
        item.episode_id: item.pattern
        for item in events
        if item.is_fraud and item.episode_id and item.pattern
    }
    per_pattern = Counter(ep_patterns.values())
    assert all(count >= 3 for count in per_pattern.values())
    assert len(ep_patterns) >= 3 * 6


def test_write_labels_jsonl(tmp_path: Path) -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(accounts=5, days=2, seed=1, fraud_rate=0.2, start=start)
    path = tmp_path / "labels.jsonl"
    write_labels(path, events)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == len(events)
    assert {row["tx_id"] for row in rows} == {str(item.transaction.id) for item in events}
    fraud_rows = [row for row in rows if row["is_fraud"]]
    assert all(row["pattern"] for row in fraud_rows)
    assert all("ring_id" in row for row in rows)
    ring_rows = [row for row in rows if row["pattern"] == "fraud_ring"]
    assert all(row["ring_id"] for row in ring_rows)


async def test_stream_posts_in_event_order_and_respects_rate() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    events = plan_simulation(accounts=3, days=2, seed=8, fraud_rate=0.0, start=start)[:5]
    clock = FakeClock()
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        Transaction.model_validate(payload)
        bodies.append(payload)
        return httpx.Response(201, json=payload)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        sent = await stream_labeled(
            events,
            rate=10,
            url="http://api",
            client=client,
            clock=clock.time,
            sleep=clock.sleep,
        )
    assert sent == 5
    assert [body["id"] for body in bodies] == [str(item.transaction.id) for item in events]
    assert clock.now == pytest.approx(0.4)


async def test_rate_zero_posts_without_sleeping() -> None:
    events = plan_simulation(
        accounts=2,
        days=1,
        seed=2,
        fraud_rate=0.0,
        start=datetime(2026, 1, 1, tzinfo=UTC),
    )[:3]
    clock = FakeClock()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json=json.loads(request.content))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await stream_labeled(
            events, rate=0, url="http://api", client=client, clock=clock.time, sleep=clock.sleep
        )
    assert clock.now == 0.0


def test_cli_defaults_and_rejects_bad_args() -> None:
    args = parse_args([])
    assert args.accounts == 50
    assert args.days == 30
    assert args.rate == 200
    assert args.fraud_rate == 0.01
    assert args.seed == 42
    with pytest.raises(SystemExit):
        parse_args(["--days", "0"])
    with pytest.raises(SystemExit):
        parse_args(["--rate", "-1"])
    with pytest.raises(SystemExit):
        parse_args(["--fraud-rate", "-0.1"])
    with pytest.raises(SystemExit):
        parse_args(["--start", "2026-01-01T00:00:00"])  # naive


def test_cli_accepts_aware_start() -> None:
    args = parse_args(["--start", "2026-01-01T00:00:00+00:00", "--days", "3"])
    assert args.start == datetime(2026, 1, 1, tzinfo=UTC)
    assert args.days == 3


def test_main_prints_send_count(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_run(_args: object) -> int:
        return 12

    monkeypatch.setattr("simulator.generate._run", fake_run)
    assert main(["--accounts", "1", "--days", "1"]) == 0
    assert "sent 12 transactions" in capsys.readouterr().out


def test_main_returns_one_on_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_run(_args: object) -> int:
        raise RuntimeError("api down")

    monkeypatch.setattr("simulator.generate._run", fake_run)
    assert main(["--accounts", "1", "--days", "1"]) == 1
    assert "api down" in capsys.readouterr().err


def test_plan_rejects_naive_start() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_simulation(accounts=1, days=1, seed=1, start=datetime(2026, 1, 1))
