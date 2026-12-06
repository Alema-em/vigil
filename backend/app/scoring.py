"""Combine rule scores and the ML anomaly score into a 0-100 risk."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.ml.features import FeatureVector
from app.ml.model import AnomalyModel
from app.rules.base import RuleResult

RiskLevel = Literal["low", "medium", "high"]

# ML alone is capped below "high": ml_signal = ML_SIGNAL_SCALE * anomaly.
# anomaly ≈ 0.667 → ml_signal 0.4 → risk 40 (medium). anomaly 1.0 → risk 60.
ML_SIGNAL_SCALE = 0.6


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    risk: int
    level: RiskLevel
    anomaly_score: float
    max_rule_score: float
    ml_signal: float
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
    ml_signal_scale: float = ML_SIGNAL_SCALE,
    medium_threshold: int = 40,
    high_threshold: int = 70,
) -> RiskAssessment:
    """Noisy-or blend so rules and ML corroborate each other.

    ml_signal = scale * anomaly_score   (scale defaults to 0.6, so ML alone never reaches high)
    risk = round(100 * (1 - (1 - max_rule_score) * (1 - ml_signal)))

    A strong ML signal alone (anomaly ≈ 0.67) lands in medium. A rule hit plus a
    moderate ML signal reaches high. Levels: low < 40, medium 40–69, high >= 70.
    """
    if not 0.0 <= anomaly_score <= 1.0:
        raise ValueError("anomaly_score must be in [0, 1]")
    if not 0.0 <= ml_signal_scale <= 1.0:
        raise ValueError("ml_signal_scale must be in [0, 1]")
    max_rule = max((result.score for result in rule_results), default=0.0)
    max_rule = min(1.0, max(0.0, max_rule))
    ml_signal = ml_signal_scale * anomaly_score
    combined = 1.0 - (1.0 - max_rule) * (1.0 - ml_signal)
    risk = int(round(100.0 * combined))
    risk = min(100, max(0, risk))
    reasons = tuple(result.reason for result in rule_results if result.triggered)
    return RiskAssessment(
        risk=risk,
        level=risk_level(risk, medium=medium_threshold, high=high_threshold),
        anomaly_score=anomaly_score,
        max_rule_score=max_rule,
        ml_signal=ml_signal,
        reasons=reasons,
    )


def score_transaction(
    rule_results: list[RuleResult],
    features: FeatureVector,
    model: AnomalyModel,
    *,
    ml_signal_scale: float = ML_SIGNAL_SCALE,
    medium_threshold: int = 40,
    high_threshold: int = 70,
) -> RiskAssessment:
    anomaly = model.anomaly_score(features)
    return combine_risk(
        rule_results,
        anomaly,
        ml_signal_scale=ml_signal_scale,
        medium_threshold=medium_threshold,
        high_threshold=high_threshold,
    )
