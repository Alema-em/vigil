"""AmountRule: Welford state in Redis, judged before the amount is folded in."""

import asyncio
import statistics

import pytest
from redis.asyncio import Redis

from app.rules import AmountRule
from tests.helpers import make_tx

USUAL = ["18.00", "22.00", "19.50", "21.00", "20.00", "23.50", "17.50", "20.50", "19.00", "21.50"]


async def _warm(rule: AmountRule, amounts: list[str], **overrides: object) -> None:
    for index, amount in enumerate(amounts):
        await rule.evaluate(make_tx(index, amount=amount, **overrides))


async def test_not_triggered_before_ten_prior_payments(redis: Redis) -> None:
    rule = AmountRule(redis)
    results = [
        await rule.evaluate(make_tx(i, amount="20.00" if i < 9 else "5000.00")) for i in range(10)
    ]
    assert not any(result.triggered for result in results)
    assert "only 9 earlier" in results[-1].reason
    assert "need 10" in results[-1].reason


async def test_first_transaction_has_no_baseline(redis: Redis) -> None:
    result = await AmountRule(redis).evaluate(make_tx(0, amount="999.00"))
    assert not result.triggered
    assert result.score == 0
    assert "only 0 earlier" in result.reason


async def test_outlier_after_ten_payments_triggers(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL)
    result = await rule.evaluate(make_tx(100, amount="500.00"))
    assert result.triggered
    assert result.name == "amount"
    assert result.score == 1.0
    assert "std above" in result.reason


async def test_judged_against_the_baseline_that_excludes_it(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL)
    outlier = 60.0
    prior = [float(value) for value in USUAL]
    mean = statistics.mean(prior)
    # The rule floors std at 10% of the mean; here that floor is above the sample std.
    expected_z = (outlier - mean) / max(statistics.stdev(prior), 0.10 * mean)
    assert expected_z > 3  # an outlier against the true baseline

    # If the outlier were folded in first, the std would grow and z would drop below 3.
    folded = [*prior, outlier]
    assert (outlier - statistics.mean(folded)) / statistics.stdev(folded) < 3

    result = await rule.evaluate(make_tx(100, amount=f"{outlier:.2f}"))
    assert result.triggered
    assert f"{expected_z:.1f} std above" in result.reason


async def test_outlier_is_folded_into_the_state_afterwards(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL)
    await rule.evaluate(make_tx(100, amount="500.00"))
    stats = await redis.hgetall("vigil:amt:acc_1")
    values = [float(value) for value in USUAL] + [500.0]
    assert int(stats["n"]) == 11
    assert float(stats["mean"]) == pytest.approx(statistics.mean(values))
    assert float(stats["m2"]) / 10 == pytest.approx(statistics.variance(values))


async def test_state_matches_a_reference_implementation(redis: Redis) -> None:
    rule = AmountRule(redis)
    amounts = [f"{(index * 7) % 90 + 5}.{index % 100:02d}" for index in range(60)]
    await _warm(rule, amounts)
    stats = await redis.hgetall("vigil:amt:acc_1")
    values = [float(value) for value in amounts]
    assert int(stats["n"]) == 60
    assert float(stats["mean"]) == pytest.approx(statistics.mean(values))
    assert float(stats["m2"]) / 59 == pytest.approx(statistics.variance(values))


async def test_amount_inside_the_normal_range_is_fine(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL)
    result = await rule.evaluate(make_tx(100, amount="24.00"))
    assert not result.triggered
    assert result.score == 0


async def test_score_scales_with_z_and_is_capped_at_one(redis: Redis) -> None:
    rule = AmountRule(redis, std_floor_ratio=0)
    await _warm(rule, USUAL)
    mean = statistics.mean(float(value) for value in USUAL)
    std = statistics.stdev(float(value) for value in USUAL)
    just_over = await rule.evaluate(make_tx(100, amount=f"{mean + 3.5 * std:.2f}"))
    assert just_over.triggered
    assert 0.5 < just_over.score < 0.7
    # A huge outlier shifts the baseline, so use a fresh account for the cap check.
    await _warm(rule, USUAL, account_id="acc_2")
    huge = await rule.evaluate(make_tx(100, account_id="acc_2", amount="100000.00"))
    assert huge.score == 1.0


async def test_zero_variance_account_does_not_trigger_on_a_tiny_difference(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, ["20.00"] * 10)
    same = await rule.evaluate(make_tx(100, amount="20.00"))
    cents = await rule.evaluate(make_tx(101, amount="20.01"))
    modest = await rule.evaluate(make_tx(102, amount="20.50"))
    assert not same.triggered
    assert not cents.triggered
    assert not modest.triggered


async def test_zero_variance_account_still_catches_a_real_outlier(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, ["20.00"] * 10)
    result = await rule.evaluate(make_tx(100, amount="100.00"))
    assert result.triggered
    assert result.score == 1.0


async def test_zero_variance_with_no_floor_uses_the_one_cent_minimum(redis: Redis) -> None:
    rule = AmountRule(redis, std_floor_ratio=0)
    await _warm(rule, ["20.00"] * 10)
    result = await rule.evaluate(make_tx(100, amount="20.10"))
    assert result.triggered  # no division by zero, effective std is one cent


async def test_lower_amounts_never_trigger(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL)
    result = await rule.evaluate(make_tx(100, amount="0.01"))
    assert not result.triggered
    assert result.score == 0


async def test_accounts_have_separate_baselines(redis: Redis) -> None:
    rule = AmountRule(redis)
    await _warm(rule, USUAL, account_id="acc_a")
    other = await rule.evaluate(make_tx(100, account_id="acc_b", amount="500.00"))
    assert not other.triggered
    assert "only 0 earlier" in other.reason


async def test_key_is_namespaced_and_has_a_ttl(redis: Redis) -> None:
    rule = AmountRule(redis, ttl_seconds=900)
    await rule.evaluate(make_tx(0, account_id="acc_ttl"))
    assert 0 < await redis.ttl("vigil:amt:acc_ttl") <= 900


async def test_concurrent_updates_keep_count_mean_and_m2_consistent(redis: Redis) -> None:
    rule = AmountRule(redis)
    amounts = [f"{10 + index % 17}.{index % 100:02d}" for index in range(80)]
    await asyncio.gather(
        *(rule.evaluate(make_tx(index, amount=amount)) for index, amount in enumerate(amounts))
    )
    stats = await redis.hgetall("vigil:amt:acc_1")
    values = [float(value) for value in amounts]
    assert int(stats["n"]) == 80
    assert float(stats["mean"]) == pytest.approx(statistics.mean(values))
    assert float(stats["m2"]) / 79 == pytest.approx(statistics.variance(values))


@pytest.mark.parametrize(
    "kwargs",
    [{"min_history": 0}, {"sigma": 0}, {"std_floor_ratio": -0.1}, {"ttl_seconds": 0}],
)
def test_rejects_invalid_configuration(redis: Redis, kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        AmountRule(redis, **kwargs)
