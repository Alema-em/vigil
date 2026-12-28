"""RuleEngine: concurrency, failure isolation and config wiring."""

import asyncio
import logging

import pytest
from redis.asyncio import Redis

from app.config import Settings
from app.models import Transaction
from app.rules import Rule, RuleEngine, RuleResult, build_rule_engine
from tests.helpers import make_tx


class Fixed(Rule):
    def __init__(self, name: str, *, triggered: bool = False) -> None:
        self.name = name  # type: ignore[misc]
        self._triggered = triggered

    async def evaluate(self, tx: Transaction) -> RuleResult:
        return RuleResult(
            name=self.name,
            triggered=self._triggered,
            score=1.0 if self._triggered else 0.0,
            reason="r",
        )


class Broken(Rule):
    name = "broken"

    async def evaluate(self, tx: Transaction) -> RuleResult:
        raise ConnectionError("redis is down")


class Cancelled(Rule):
    name = "cancelled"

    async def evaluate(self, tx: Transaction) -> RuleResult:
        raise asyncio.CancelledError


async def test_returns_every_result_in_rule_order() -> None:
    engine = RuleEngine([Fixed("a"), Fixed("b", triggered=True), Fixed("c")])
    results = await engine.evaluate(make_tx())
    assert [result.name for result in results] == ["a", "b", "c"]
    assert [result.triggered for result in results] == [False, True, False]


async def test_no_rules_gives_no_results() -> None:
    assert await RuleEngine([]).evaluate(make_tx()) == []


async def test_rules_run_concurrently() -> None:
    # Each rule waits for the other to start. Run one after another this would deadlock.
    started = [asyncio.Event(), asyncio.Event()]

    class Waits(Rule):
        def __init__(self, name: str, mine: int) -> None:
            self.name = name  # type: ignore[misc]
            self._mine = mine

        async def evaluate(self, tx: Transaction) -> RuleResult:
            started[self._mine].set()
            await started[1 - self._mine].wait()
            return RuleResult(name=self.name, triggered=False, score=0, reason="r")

    engine = RuleEngine([Waits("first", 0), Waits("second", 1)])
    results = await asyncio.wait_for(engine.evaluate(make_tx()), timeout=2)
    assert [result.name for result in results] == ["first", "second"]


async def test_one_failing_rule_is_logged_and_the_rest_still_report(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = RuleEngine([Fixed("a", triggered=True), Broken(), Fixed("c")])
    with caplog.at_level(logging.ERROR, logger="app.rules.engine"):
        results = await engine.evaluate(make_tx())
    assert [result.name for result in results] == ["a", "c"]
    assert "rule broken failed" in caplog.text
    assert "redis is down" in caplog.text


async def test_all_rules_failing_gives_an_empty_list() -> None:
    assert await RuleEngine([Broken()]).evaluate(make_tx()) == []


async def test_cancellation_is_not_swallowed() -> None:
    with pytest.raises(asyncio.CancelledError):
        await RuleEngine([Fixed("a"), Cancelled()]).evaluate(make_tx())


def test_duplicate_rule_names_are_rejected() -> None:
    with pytest.raises(ValueError, match="unique"):
        RuleEngine([Fixed("same"), Fixed("same")])


def test_exposes_its_rules() -> None:
    rules = [Fixed("a"), Fixed("b")]
    assert RuleEngine(rules).rules == tuple(rules)


async def test_default_engine_has_the_four_rules(redis: Redis) -> None:
    engine = build_rule_engine(redis, Settings())
    assert [rule.name for rule in engine.rules] == [
        "velocity",
        "geo",
        "amount",
        "shared_device",
    ]


async def test_default_engine_evaluates_a_first_transaction(redis: Redis) -> None:
    results = await build_rule_engine(redis, Settings()).evaluate(make_tx())
    assert {result.name for result in results} == {
        "velocity",
        "geo",
        "amount",
        "shared_device",
    }
    assert not any(result.triggered for result in results)


async def test_settings_change_the_thresholds(redis: Redis) -> None:
    engine = build_rule_engine(redis, Settings(velocity_max_payments=1, velocity_window_seconds=30))
    await engine.evaluate(make_tx(0))
    results = await engine.evaluate(make_tx(1))
    velocity = next(result for result in results if result.name == "velocity")
    assert velocity.triggered
    assert "30s" in velocity.reason


async def test_settings_set_the_redis_ttls(redis: Redis) -> None:
    settings = Settings(
        velocity_window_seconds=50, velocity_ttl_multiplier=3, state_ttl_seconds=999
    )
    await build_rule_engine(redis, settings).evaluate(make_tx())
    assert 100 < await redis.ttl("vigil:vel:card_1") <= 150
    assert 900 < await redis.ttl("vigil:geo:card_1") <= 999
    assert 900 < await redis.ttl("vigil:amt:acc_1") <= 999
    window = settings.shared_device_window_seconds * settings.velocity_ttl_multiplier
    assert window - 50 < await redis.ttl("vigil:sd:dev_1") <= window
