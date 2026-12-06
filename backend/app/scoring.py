"""Combine rule scores and the ML anomaly score into a 0-100 risk."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.ml.features import FeatureVector
from app.ml.model import AnomalyModel
from app.rules.base import RuleResult

RiskLevel = Literal["low", "medium", "high"]


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    risk: int
    level: RiskLevel
    anomaly_score: float
    max_rule_score: float
    reasons: tuple[str, ...]


def risk_level(risk: int, *, medium: int = 40, high: int = 70) -> RiskLevel:
    if risk >= high:
        return "high"
    if risk >= medium:
        return "medium"
    return "low"


def combine_risk(
    rule_results: list[RuleResult],
    anomaly_score: float,
    *,
    rule_weight: float = 0.6,
    ml_weight: float = 0.4,
    medium_threshold: int = 40,
    high_threshold: int = 70,
) -> RiskAssessment:
    """PLAN.md: final = min(100, round(100 * (0.6 * max_rule + 0.4 * ml)))."""
    if not 0.0 <= anomaly_score <= 1.0:
        raise ValueError("anomaly_score must be in [0, 1]")
    max_rule = max((result.score for result in rule_results), default=0.0)
    max_rule = min(1.0, max(0.0, max_rule))
    raw = 100.0 * (rule_weight * max_rule + ml_weight * anomaly_score)
    risk = min(100, int(round(raw)))
    reasons = tuple(result.reason for result in rule_results if result.triggered)
    return RiskAssessment(
        risk=risk,
        level=risk_level(risk, medium=medium_threshold, high=high_threshold),
        anomaly_score=anomaly_score,
        max_rule_score=max_rule,
        reasons=reasons,
    )


def score_transaction(
    rule_results: list[RuleResult],
    features: FeatureVector,
    model: AnomalyModel,
    *,
    medium_threshold: int = 40,
    high_threshold: int = 70,
) -> RiskAssessment:
    anomaly = model.anomaly_score(features)
    return combine_risk(
        rule_results,
        anomaly,
        medium_threshold=medium_threshold,
        high_threshold=high_threshold,
    )
