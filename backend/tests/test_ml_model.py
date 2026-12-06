"""Anomaly model score range and missing-model fallback."""

from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import IsolationForest

from app.ml.features import FeatureVector
from app.ml.model import (
    AnomalyModel,
    _decision_to_anomaly,
    load_anomaly_model,
    save_anomaly_model,
)


def _vector(*values: float) -> FeatureVector:
    assert len(values) == 6
    return FeatureVector(tuple(values))


def test_decision_to_anomaly_is_in_unit_interval() -> None:
    for decision in (-2.0, -0.5, 0.0, 0.5, 2.0):
        score = _decision_to_anomaly(decision)
        assert 0.0 <= score <= 1.0
    assert _decision_to_anomaly(0.0) == pytest.approx(0.5)
    assert _decision_to_anomaly(-1.0) > 0.5
    assert _decision_to_anomaly(1.0) < 0.5


def test_missing_model_scores_zero(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "missing.joblib"
    with caplog.at_level("WARNING"):
        model = load_anomaly_model(path)
    assert not model.is_ready
    assert model.anomaly_score(_vector(0, 0, 0, 0, 1, 0)) == 0.0
    assert "not found" in caplog.text


def test_trained_model_scores_in_unit_interval(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    normal = rng.normal(size=(200, 6))
    estimator = IsolationForest(random_state=0, contamination="auto").fit(normal)
    path = save_anomaly_model(estimator, tmp_path / "model.joblib")
    model = load_anomaly_model(path)
    assert model.is_ready
    for row in normal[:20]:
        score = model.anomaly_score(FeatureVector(tuple(float(x) for x in row)))
        assert 0.0 <= score <= 1.0
    outlier = model.anomaly_score(_vector(20, 20, 20, 0, 1, 20))
    inlier = model.anomaly_score(FeatureVector(tuple(float(x) for x in normal[0])))
    assert outlier >= inlier


def test_empty_model_wrapper() -> None:
    model = AnomalyModel()
    assert model.anomaly_score(_vector(1, 1, 1, 1, 1, 1)) == 0.0
