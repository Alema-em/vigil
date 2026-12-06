"""VelocityRule against fakeredis. Event time drives every window."""

import asyncio

import pytest
from redis.asyncio import Redis

from app.rules import VelocityRule
from tests.helpers import make_tx


async def _burst(rule: VelocityRule, count: int, *, step: float = 1, **overrides: object) -> list:
    return [await rule.evaluate(make_tx(i * step, **overrides)) for i in range(count)]


async def test_five_payments_are_within_the_default_limit(redis: Redis) -> None:
    results = await _burst(VelocityRule(redis), 5)
    assert not any(result.triggered for result in results)
    assert all(result.score == 0 for result in results)


async def test_sixth_payment_in_the_window_triggers(redis: Redis) -> None:
    results = await _burst(VelocityRule(redis), 6)
    assert [result.triggered for result in results] == [False] * 5 + [True]
    assert results[-1].name == "velocity"
    assert "6 payments" in results[-1].reason
    assert "1 over" in results[-1].reason


async def test_score_grows_with_the_overage_and_caps_at_one(redis: Redis) -> None:
    results = await _burst(VelocityRule(redis), 12)
    scores = [result.score for result in results[5:]]
    assert scores[0] == pytest.approx(0.6)
    assert scores == sorted(scores)
    assert scores[-1] == 1.0
    assert all(0 < score <= 1 for score in scores)


async def test_payments_outside_the_window_do_not_count(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=2, window_seconds=60)
    await rule.evaluate(make_tx(0))
    await rule.evaluate(make_tx(10))
    third = await rule.evaluate(make_tx(20))
    assert third.triggered
    later = await rule.evaluate(make_tx(500))
    assert not later.triggered
    assert "1 payment(s)" in later.reason


async def test_a_payment_exactly_one_window_old_is_outside_it(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=1, window_seconds=120)
    await rule.evaluate(make_tx(0))
    result = await rule.evaluate(make_tx(120))
    assert not result.triggered
    inside = await rule.evaluate(make_tx(121))
    assert inside.triggered


async def test_old_entries_are_trimmed_on_each_call(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=5, window_seconds=60)
    for i in range(4):
        await rule.evaluate(make_tx(i))
    await rule.evaluate(make_tx(1000))
    assert await redis.zcard("vigil:vel:card_1") == 1


async def test_cards_are_counted_separately(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=2, window_seconds=60)
    for i in range(3):
        await rule.evaluate(make_tx(i, card_id="card_a"))
    other = await rule.evaluate(make_tx(3, card_id="card_b"))
    assert not other.triggered


async def test_uses_event_time_not_wall_clock(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=1, window_seconds=60)
    # Replayed history from long ago: the window is still judged on the timestamps.
    first = await rule.evaluate(make_tx(-10_000_000))
    second = await rule.evaluate(make_tx(-10_000_000 + 5))
    assert not first.triggered
    assert second.triggered


async def test_late_payment_is_not_charged_for_later_ones(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=3, window_seconds=60)
    for i in (100, 101, 102, 103):
        await rule.evaluate(make_tx(i))
    late = await rule.evaluate(make_tx(0))
    assert not late.triggered
    assert "1 payment(s)" in late.reason


async def test_replaying_the_same_transaction_does_not_double_count(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=1, window_seconds=60)
    tx = make_tx(0)
    await rule.evaluate(tx)
    again = await rule.evaluate(tx)
    assert not again.triggered
    assert await redis.zcard("vigil:vel:card_1") == 1


async def test_key_is_namespaced_and_has_a_ttl(redis: Redis) -> None:
    rule = VelocityRule(redis, window_seconds=60)
    await rule.evaluate(make_tx(0, card_id="card_ttl"))
    assert await redis.exists("vigil:vel:card_ttl") == 1
    assert 0 < await redis.ttl("vigil:vel:card_ttl") <= 120


async def test_explicit_ttl_is_applied(redis: Redis) -> None:
    rule = VelocityRule(redis, window_seconds=60, ttl_seconds=900)
    await rule.evaluate(make_tx(0))
    assert 800 < await redis.ttl("vigil:vel:card_1") <= 900


async def test_concurrent_payments_are_all_recorded(redis: Redis) -> None:
    rule = VelocityRule(redis, max_payments=5, window_seconds=120)
    results = await asyncio.gather(*(rule.evaluate(make_tx(i * 0.01)) for i in range(30)))
    assert await redis.zcard("vigil:vel:card_1") == 30
    assert sum(result.triggered for result in results) == 25


@pytest.mark.parametrize(("max_payments", "window"), [(0, 60), (5, 0), (-1, 60), (5, -5)])
def test_rejects_invalid_configuration(redis: Redis, max_payments: int, window: int) -> None:
    with pytest.raises(ValueError):
        VelocityRule(redis, max_payments=max_payments, window_seconds=window)
