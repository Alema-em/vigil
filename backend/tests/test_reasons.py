"""ML reason templates from feature deviations."""

from app.ml.features import FEATURE_NAMES, FeatureVector
from app.ml.reasons import alert_reasons, ml_reasons


def _features(**overrides: float) -> FeatureVector:
    values = {
        "amount_zscore": 0.0,
        "seconds_since_last": 3600.0,
        "distance_from_home_km": 1.0,
        "merchant_category_freq": 0.5,
        "new_device": 0.0,
        "card_payments_10m": 0.0,
    }
    values.update(overrides)
    return FeatureVector(tuple(values[name] for name in FEATURE_NAMES))


_MEANS = [0.0, 3600.0, 5.0, 0.4, 0.05, 0.2]
_STDS = [1.0, 1800.0, 10.0, 0.2, 0.2, 0.5]


def test_no_ml_reasons_below_threshold() -> None:
    assert ml_reasons(_features(new_device=1.0), 0.49, means=_MEANS, stds=_STDS) == []


def test_new_device_and_amount_map_to_templates() -> None:
    reasons = ml_reasons(
        _features(new_device=1.0, amount_zscore=6.0),
        0.8,
        means=_MEANS,
        stds=_STDS,
    )
    assert "payment from a device not seen on this account" in reasons
    assert "amount is unusually high for this account" in reasons
    assert len(reasons) <= 2


def test_missing_stats_uses_fallback() -> None:
    reasons = ml_reasons(_features(), 0.7, means=None, stds=None)
    assert reasons == ["the payment looks unusual compared with recent normal traffic"]


def test_alert_reasons_keep_rule_text_first() -> None:
    reasons = alert_reasons(
        ["6 payments on this card in 120 s"],
        _features(card_payments_10m=8.0),
        0.9,
        means=_MEANS,
        stds=_STDS,
    )
    assert reasons[0] == "6 payments on this card in 120 s"
    assert "many payments on this card in the last 10 minutes" in reasons
