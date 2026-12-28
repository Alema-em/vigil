"""SharedDeviceRule against fakeredis. Distinct accounts are counted in event time."""

import asyncio

import pytest
from redis.asyncio import Redis

from app.rules import SharedDeviceRule
from tests.helpers import make_tx


async def _pay(
    rule: SharedDeviceRule,
    offset: float,
    *,
    account_id: str,
    device_id: str = "dev_shared",
) -> object:
    return await rule.evaluate(
        make_tx(offset, account_id=account_id, card_id=f"card_{account_id}", device_id=device_id)
    )


async def test_three_accounts_stay_within_the_default_limit(redis: Redis) -> None:
    rule = SharedDeviceRule(redis)
    results = [await _pay(rule, index, account_id=f"acc_{index}") for index in range(3)]
    assert not any(result.triggered for result in results)
    assert all(result.score == 0 for result in results)


async def test_fourth_account_on_the_device_triggers(redis: Redis) -> None:
    rule = SharedDeviceRule(redis)
    results = [await _pay(rule, index, account_id=f"acc_{index}") for index in range(4)]
    assert [result.triggered for result in results] == [False, False, False, True]
    assert results[-1].name == "shared_device"
    assert results[-1].reason == "device used by 4 accounts in 24h (limit 3)"
    assert results[-1].score == pytest.approx(0.5 * 4 / 3)


async def test_score_reaches_one_at_twice_the_threshold(redis: Redis) -> None:
    rule = SharedDeviceRule(redis)
    results = [await _pay(rule, index, account_id=f"acc_{index}") for index in range(6)]
    assert results[-1].triggered
    assert results[-1].score == pytest.approx(1.0)


async def test_same_account_reusing_the_device_does_not_raise_the_count(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=1, window_seconds=3600)
    first = await _pay(rule, 0, account_id="acc_a")
    second = await _pay(rule, 10, account_id="acc_a")
    assert not first.triggered
    assert not second.triggered
    third = await _pay(rule, 20, account_id="acc_b")
    assert third.triggered


async def test_accounts_outside_the_window_do_not_count(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=1, window_seconds=60)
    await _pay(rule, 0, account_id="acc_a")
    later = await _pay(rule, 120, account_id="acc_b")
    assert not later.triggered
    assert "1 account" in later.reason


async def test_devices_are_counted_separately(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=1, window_seconds=3600)
    await _pay(rule, 0, account_id="acc_a", device_id="dev_a")
    other = await _pay(rule, 1, account_id="acc_b", device_id="dev_b")
    assert not other.triggered


async def test_late_payment_is_not_charged_for_later_accounts(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=1, window_seconds=3600)
    await _pay(rule, 100, account_id="acc_a")
    await _pay(rule, 101, account_id="acc_b")
    late = await _pay(rule, 0, account_id="acc_c")
    assert not late.triggered
    assert "1 account" in late.reason


async def test_replaying_the_same_transaction_does_not_double_count(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=1, window_seconds=3600)
    tx = make_tx(0, account_id="acc_a", device_id="dev_shared")
    await rule.evaluate(tx)
    again = await rule.evaluate(tx)
    assert not again.triggered
    assert await redis.zcard("vigil:sd:dev_shared") == 1


async def test_keys_are_namespaced_and_have_a_ttl(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, window_seconds=60)
    await _pay(rule, 0, account_id="acc_ttl", device_id="dev_ttl")
    assert await redis.exists("vigil:sd:dev_ttl") == 1
    assert await redis.exists("vigil:acctdev:acc_ttl") == 1
    assert 0 < await redis.ttl("vigil:sd:dev_ttl") <= 120
    assert 0 < await redis.ttl("vigil:acctdev:acc_ttl") <= 120


async def test_concurrent_accounts_are_all_recorded(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, max_accounts=3, window_seconds=3600)
    results = await asyncio.gather(
        *(_pay(rule, index * 0.01, account_id=f"acc_{index}") for index in range(8))
    )
    members = await redis.zrange("vigil:sd:dev_shared", 0, -1)
    accounts = {str(member).split("|", 1)[0] for member in members}
    assert accounts == {f"acc_{index}" for index in range(8)}
    assert any(result.triggered for result in results)


@pytest.mark.parametrize(("max_accounts", "window"), [(0, 60), (3, 0), (-1, 60), (3, -5)])
def test_rejects_invalid_configuration(redis: Redis, max_accounts: int, window: int) -> None:
    with pytest.raises(ValueError):
        SharedDeviceRule(redis, max_accounts=max_accounts, window_seconds=window)
