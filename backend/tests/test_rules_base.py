"""RuleResult validation and the shared score curve."""

import math

import pytest
from pydantic import ValidationError

from app.models import Transaction
from app.rules import Rule, RuleResult
from app.rules.base import scaled_score


def test_rule_result_accepts_the_score_boundaries() -> None:
    assert RuleResult(name="x", triggered=False, score=0, reason="ok").score == 0
    assert RuleResult(name="x", triggered=True, score=1, reason="bad").score == 1


@pytest.mark.parametrize("score", [-0.01, 1.01, math.nan])
def test_rule_result_rejects_scores_outside_zero_to_one(score: float) -> None:
    with pytest.raises(ValidationError):
        RuleResult(name="x", triggered=True, score=score, reason="r")


def test_rule_result_requires_a_name() -> None:
    with pytest.raises(ValidationError):
        RuleResult(name="", triggered=True, score=0.5, reason="r")


def test_rule_result_is_immutable() -> None:
    result = RuleResult(name="x", triggered=True, score=0.5, reason="r")
    with pytest.raises(ValidationError):
        result.score = 0.9  # type: ignore[misc]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0.0), (5, 0.5), (7.5, 0.75), (10, 1.0), (50, 1.0), (math.inf, 1.0), (-3, 0.0)],
)
def test_scaled_score_is_half_at_threshold_and_capped(value: float, expected: float) -> None:
    assert scaled_score(value, 5) == pytest.approx(expected)


@pytest.mark.parametrize("threshold", [0, -1])
def test_scaled_score_rejects_non_positive_thresholds(threshold: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        scaled_score(1, threshold)


def test_rule_cannot_be_instantiated_without_evaluate() -> None:
    class Incomplete(Rule):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


async def test_a_concrete_rule_returns_its_result() -> None:
    class Always(Rule):
        name = "always"

        async def evaluate(self, tx: Transaction) -> RuleResult:
            return RuleResult(name=self.name, triggered=True, score=1, reason="always")

    from tests.helpers import make_tx

    assert (await Always().evaluate(make_tx())).triggered is True
