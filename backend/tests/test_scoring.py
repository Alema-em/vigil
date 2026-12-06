"""Combined risk formula and level thresholds."""

import pytest

from app.rules.base import RuleResult
from app.scoring import combine_risk, risk_level


def test_risk_level_boundaries() -> None:
    assert risk_level(0) == "low"
    assert risk_level(39) == "low"
    assert risk_level(40) == "medium"
    assert risk_level(69) == "medium"
    assert risk_level(70) == "high"
    assert risk_level(100) == "high"


def test_combine_risk_formula_on_handmade_inputs() -> None:
    rules = [
        RuleResult(name="velocity", triggered=True, score=1.0, reason="burst"),
        RuleResult(name="geo", triggered=False, score=0.0, reason="ok"),
    ]
    # 100 * (0.6 * 1.0 + 0.4 * 0.5) = 80
    assessment = combine_risk(rules, 0.5)
    assert assessment.risk == 80
    assert assessment.level == "high"
    assert assessment.anomaly_score == 0.5
    assert assessment.max_rule_score == 1.0
    assert assessment.reasons == ("burst",)


def test_combine_risk_caps_at_100() -> None:
    rules = [RuleResult(name="velocity", triggered=True, score=1.0, reason="x")]
    assert combine_risk(rules, 1.0).risk == 100


def test_combine_risk_with_no_rules_is_ml_only() -> None:
    # 100 * (0.6 * 0 + 0.4 * 0.5) = 20
    assessment = combine_risk([], 0.5)
    assert assessment.risk == 20
    assert assessment.level == "low"
    assert assessment.reasons == ()


def test_combine_risk_rejects_out_of_range_anomaly() -> None:
    with pytest.raises(ValueError):
        combine_risk([], 1.5)
