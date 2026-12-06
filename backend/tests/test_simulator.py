"""Account profiles and the paced normal-traffic stream."""

import json
import random
from datetime import UTC, datetime

import httpx
import pytest

from app.models import Transaction
from simulator.generate import (
    build_transaction,
    generate_accounts,
    main,
    parse_args,
    stream_transactions,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def _business_fields(payload: dict[str, object]) -> dict[str, object]:
    copied = dict(payload)
    copied.pop("id", None)
    copied.pop("timestamp", None)
    return copied


def test_same_seed_builds_the_same_accounts() -> None:
    first = generate_accounts(12, seed=7)
    second = generate_accounts(12, seed=7)
    assert first == second


def test_different_seeds_change_the_profile() -> None:
    assert generate_accounts(12, seed=1) != generate_accounts(12, seed=2)


def test_rejects_zero_accounts() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        generate_accounts(0, seed=1)


@pytest.mark.parametrize("seed", range(15))
def test_each_account_matches_the_normal_profile(seed: int) -> None:
    accounts = generate_accounts(6, seed)
    assert len(accounts) == 6
    for index, account in enumerate(accounts):
        assert account.account_id == f"acc_{index:05d}"
        assert account.card_id == f"card_{index:05d}"
        assert account.home_city
        assert -90 <= account.home_lat <= 90
        assert -180 <= account.home_lon <= 180
        assert account.spend_min > 0
        assert account.spend_max > account.spend_min
        assert 3 <= len(account.merchants) <= 8
        assert len(set(account.merchants)) == len(account.merchants)
        assert 1 <= len(account.devices) <= 2
        assert len(set(account.devices)) == len(account.devices)


def test_transactions_stay_inside_the_account_profile() -> None:
    account = generate_accounts(1, seed=4)[0]
    rng = random.Random(99)
    when = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    for _ in range(40):
        transaction = build_transaction(account, rng, when=when)
        assert transaction.account_id == account.account_id
        assert transaction.card_id == account.card_id
        assert transaction.currency == "USD"
        assert transaction.timestamp == when
        merchant_ids = {merchant.merchant_id for merchant in account.merchants}
        assert transaction.merchant_id in merchant_ids
        matched = next(
            merchant
            for merchant in account.merchants
            if merchant.merchant_id == transaction.merchant_id
        )
        assert transaction.merchant_category == matched.category
        assert transaction.device_id in account.devices
        assert account.spend_min <= transaction.amount <= account.spend_max
        assert abs(transaction.lat - account.home_lat) <= 0.050001
        assert abs(transaction.lon - account.home_lon) <= 0.050001


def test_sampling_is_reproducible_except_for_the_id() -> None:
    account = generate_accounts(3, seed=5)[0]
    when = datetime(2026, 4, 2, tzinfo=UTC)
    first = build_transaction(account, random.Random(11), when=when)
    second = build_transaction(account, random.Random(11), when=when)
    assert first.model_dump(exclude={"id"}) == second.model_dump(exclude={"id"})
    assert first.id != second.id


async def _capture(seed: int, rate: float, duration: float) -> list[dict[str, object]]:
    accounts = generate_accounts(4, seed=3)
    clock = FakeClock()
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        Transaction.model_validate(payload)
        bodies.append(payload)
        return httpx.Response(201, json=payload)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        sent = await stream_transactions(
            accounts,
            seed=seed,
            rate=rate,
            duration=duration,
            url="http://api",
            client=client,
            clock=clock.time,
            sleep=clock.sleep,
        )
    assert sent == len(bodies)
    return bodies


async def test_stream_paces_and_repeats_the_pattern() -> None:
    first = await _capture(seed=8, rate=5, duration=1)
    second = await _capture(seed=8, rate=5, duration=1)
    assert len(first) == 5
    assert [_business_fields(item) for item in first] == [_business_fields(item) for item in second]
    assert len({item["id"] for item in first}) == len(first)


async def test_short_window_sends_the_opening_transaction() -> None:
    bodies = await _capture(seed=1, rate=1, duration=0.5)
    assert len(bodies) == 1


async def test_stream_rejects_bad_arguments() -> None:
    accounts = generate_accounts(1, seed=1)
    transport = httpx.MockTransport(lambda request: httpx.Response(201))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ValueError):
            await stream_transactions(
                accounts,
                seed=1,
                rate=0,
                duration=1,
                url="http://api",
                client=client,
            )
        with pytest.raises(ValueError):
            await stream_transactions(
                [],
                seed=1,
                rate=1,
                duration=1,
                url="http://api",
                client=client,
            )


async def test_stream_raises_when_the_api_rejects_a_row() -> None:
    accounts = generate_accounts(1, seed=1)
    clock = FakeClock()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, text="invalid")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(RuntimeError, match="POST /transactions failed"):
            await stream_transactions(
                accounts,
                seed=1,
                rate=1,
                duration=1,
                url="http://api/",
                client=client,
                clock=clock.time,
                sleep=clock.sleep,
            )


@pytest.mark.parametrize(
    "argv",
    [
        ["--rate", "0", "--accounts", "1", "--duration", "1"],
        ["--rate", "1", "--accounts", "0", "--duration", "1"],
        ["--rate", "1", "--accounts", "1", "--duration", "0"],
        ["--rate", "-3", "--accounts", "2", "--duration", "2"],
    ],
)
def test_cli_rejects_invalid_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)


def test_cli_defaults() -> None:
    args = parse_args([])
    assert args.rate == 5
    assert args.accounts == 20
    assert args.duration == 10
    assert args.seed == 42
    assert args.url == "http://127.0.0.1:8000"


def test_main_prints_the_send_count(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_run(_args: object) -> int:
        return 4

    monkeypatch.setattr("simulator.generate._run", fake_run)
    assert main(["--rate", "1", "--accounts", "1", "--duration", "1"]) == 0
    assert "sent 4 transactions" in capsys.readouterr().out


def test_main_returns_one_when_the_stream_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_run(_args: object) -> int:
        raise RuntimeError("api down")

    monkeypatch.setattr("simulator.generate._run", fake_run)
    assert main(["--rate", "1", "--accounts", "1", "--duration", "1"]) == 1
    assert "api down" in capsys.readouterr().err
