"""Noisy-or risk formula and level thresholds."""

import pytest

from app.rules.base import RuleResult
from app.scoring import ML_SIGNAL_SCALE, combine_risk, risk_level


def test_risk_level_boundaries() -> None:
    assert risk_level(0) == "low"
    assert risk_level(39) == "low"
    assert risk_level(40) == "medium"
    assert risk_level(69) == "medium"
    assert risk_level(70) == "high"
    assert risk_level(100) == "high"


def test_ml_alone_below_medium_cut() -> None:
    # anomaly 0.5 → ml_signal 0.3 → risk 30
    assessment = combine_risk([], 0.5)
    assert assessment.risk == 30
    assert assessment.level == "low"
    assert assessment.ml_signal == pytest.approx(0.3)


def test_ml_alone_above_medium_cut() -> None:
    # anomaly ≈ 0.667 → ml_signal 0.4 → risk 40
    assessment = combine_risk([], 2.0 / 3.0)
    assert assessment.risk == 40
    assert assessment.level == "medium"


def test_ml_alone_cannot_reach_high() -> None:
    assessment = combine_risk([], 1.0)
    assert assessment.risk == int(round(100 * ML_SIGNAL_SCALE))
    assert assessment.risk == 60
    assert assessment.level == "medium"


def test_rule_alone_unchanged_by_zero_ml() -> None:
    rules = [RuleResult(name="velocity", triggered=True, score=0.5, reason="burst")]
    assessment = combine_risk(rules, 0.0)
    assert assessment.risk == 50
    assert assessment.level == "medium"
    assert assessment.reasons == ("burst",)


def test_both_together_higher_than_either() -> None:
    rules = [RuleResult(name="velocity", triggered=True, score=0.5, reason="burst")]
    rule_only = combine_risk(rules, 0.0).risk
    ml_only = combine_risk([], 0.5).risk
    both = combine_risk(rules, 0.5).risk
    assert both > rule_only
    assert both > ml_only


def test_monotonic_in_both_inputs() -> None:
    rules_lo = [RuleResult(name="v", triggered=True, score=0.3, reason="r")]
    rules_hi = [RuleResult(name="v", triggered=True, score=0.8, reason="r")]
    assert combine_risk(rules_lo, 0.2).risk <= combine_risk(rules_hi, 0.2).risk
    assert combine_risk(rules_lo, 0.2).risk <= combine_risk(rules_lo, 0.9).risk


def test_risk_bounded_zero_to_one_hundred() -> None:
    rules = [RuleResult(name="v", triggered=True, score=1.0, reason="r")]
    assert 0 <= combine_risk([], 0.0).risk <= 100
    assert 0 <= combine_risk(rules, 1.0).risk <= 100
    assert combine_risk(rules, 1.0).risk == 100


def test_combine_risk_rejects_out_of_range_anomaly() -> None:
    with pytest.raises(ValueError):
        combine_risk([], 1.5)
