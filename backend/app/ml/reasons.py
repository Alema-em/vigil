"""Plain-language reasons from features that deviate from training normals."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.ml.features import FEATURE_NAMES, FeatureVector

# Templates keyed by feature name. Direction: +1 means a high value is unusual,
# -1 means a low value is unusual.
_TEMPLATES: dict[str, tuple[str, int]] = {
    "amount_zscore": ("amount is unusually high for this account", 1),
    "seconds_since_last": ("payment arrived unusually soon after the previous one", -1),
    "distance_from_home_km": ("payment far from the account's home area", 1),
    "merchant_category_freq": ("merchant category is unusual for this account", -1),
    "new_device": ("payment from a device not seen on this account", 1),
    "card_payments_10m": ("many payments on this card in the last 10 minutes", 1),
}

ANOMALY_REASON_THRESHOLD = 0.5
_MAX_ML_REASONS = 2
_FALLBACK = "the payment looks unusual compared with recent normal traffic"


def feature_deviations(
    features: FeatureVector,
    means: Sequence[float],
    stds: Sequence[float],
) -> list[tuple[str, float]]:
    """Return (feature, signed z in the unusual direction), largest first."""
    if len(means) != len(FEATURE_NAMES) or len(stds) != len(FEATURE_NAMES):
        return []
    scored: list[tuple[str, float]] = []
    values = features.as_dict()
    for index, name in enumerate(FEATURE_NAMES):
        _template, direction = _TEMPLATES[name]
        std = float(stds[index])
        if std <= 0:
            std = 1e-6
        z = (float(values[name]) - float(means[index])) / std
        scored.append((name, direction * z))
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored


def ml_reasons(
    features: FeatureVector,
    anomaly_score: float,
    *,
    means: Sequence[float] | None,
    stds: Sequence[float] | None,
) -> list[str]:
    """Up to two feature reasons when the anomaly score is at least 0.5."""
    if anomaly_score < ANOMALY_REASON_THRESHOLD:
        return []
    if means is None or stds is None:
        return [_FALLBACK]
    ranked = feature_deviations(features, means, stds)
    reasons: list[str] = []
    for name, score in ranked:
        if score <= 0:
            continue
        reasons.append(_TEMPLATES[name][0])
        if len(reasons) >= _MAX_ML_REASONS:
            break
    return reasons or [_FALLBACK]


def alert_reasons(
    rule_reasons: Sequence[str],
    features: FeatureVector,
    anomaly_score: float,
    *,
    means: Sequence[float] | None,
    stds: Sequence[float] | None,
) -> list[str]:
    """Rule reasons first, then ML reasons. Duplicates are dropped, order kept."""
    seen: set[str] = set()
    out: list[str] = []
    for reason in list(rule_reasons) + ml_reasons(features, anomaly_score, means=means, stds=stds):
        if reason and reason not in seen:
            seen.add(reason)
            out.append(reason)
    return out


def stats_from_mapping(
    payload: Mapping[str, object] | None,
) -> tuple[list[float], list[float]] | None:
    if not payload:
        return None
    means = payload.get("means")
    stds = payload.get("stds")
    if not isinstance(means, list) or not isinstance(stds, list):
        return None
    if len(means) != len(FEATURE_NAMES) or len(stds) != len(FEATURE_NAMES):
        return None
    return [float(x) for x in means], [float(x) for x in stds]
