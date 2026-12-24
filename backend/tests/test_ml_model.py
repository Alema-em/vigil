"""Calibrated anomaly model: score range, fallback, live/offline parity."""

from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import IsolationForest

from app.ml.calibration import (
    calibrate_raw_score,
    percentile_to_anomaly,
    raw_from_decision,
)
from app.ml.features import FeatureVector
from app.ml.model import AnomalyModel, load_anomaly_model, save_anomaly_model


def _vector(*values: float) -> FeatureVector:
    assert len(values) == 6
    return FeatureVector(tuple(values))


def test_percentile_anchors() -> None:
    assert percentile_to_anomaly(0.0) == 0.0
    assert percentile_to_anomaly(0.99) == pytest.approx(0.5)
    assert percentile_to_anomaly(0.999) == pytest.approx(0.9)
    assert percentile_to_anomaly(1.0) == pytest.approx(1.0)
    assert 0.0 <= percentile_to_anomaly(0.5) < 0.5


def test_raw_from_decision() -> None:
    assert raw_from_decision(0.5) == pytest.approx(-0.5)
    assert raw_from_decision(-0.2) == pytest.approx(0.2)


def test_missing_model_scores_zero(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "missing.joblib"
    with caplog.at_level("WARNING"):
        model = load_anomaly_model(path)
    assert not model.is_ready
    assert model.anomaly_score(_vector(0, 0, 0, 0, 1, 0)) == 0.0
    assert "not found" in caplog.text


def test_model_without_calibration_scores_zero(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import joblib

    path = tmp_path / "uncalibrated.joblib"
    estimator = IsolationForest(random_state=0).fit(np.random.default_rng(0).normal(size=(50, 6)))
    joblib.dump({"model": estimator, "feature_names": list(range(6))}, path)
    # Wrong feature names also fails closed; use matching names without calibration.
    from app.ml.features import FEATURE_NAMES

    joblib.dump({"model": estimator, "feature_names": list(FEATURE_NAMES)}, path)
    with caplog.at_level("WARNING"):
        model = load_anomaly_model(path)
    assert model.anomaly_score(_vector(1, 1, 1, 1, 1, 1)) == 0.0
    assert "calibration" in caplog.text


def test_calibrated_model_scores_in_unit_interval(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    normal = rng.normal(size=(300, 6))
    estimator = IsolationForest(random_state=0, contamination="auto").fit(normal[:200])
    cal_raw = -estimator.decision_function(normal[200:])
    path = save_anomaly_model(estimator, tmp_path / "model.joblib", calibration_scores=cal_raw)
    model = load_anomaly_model(path)
    assert model.is_ready
    for row in normal[200:220]:
        score = model.anomaly_score(FeatureVector(tuple(float(x) for x in row)))
        assert 0.0 <= score <= 1.0
    outlier = model.anomaly_score(_vector(20, 20, 20, 0, 1, 20))
    inlier = model.anomaly_score(FeatureVector(tuple(float(x) for x in normal[200])))
    assert outlier >= inlier


def test_live_and_offline_scoring_parity(tmp_path: Path) -> None:
    """The same AnomalyModel.anomaly_score is used online and offline."""
    rng = np.random.default_rng(1)
    data = rng.normal(size=(100, 6))
    estimator = IsolationForest(random_state=1).fit(data)
    cal = np.sort(-estimator.decision_function(data))
    path = save_anomaly_model(estimator, tmp_path / "m.joblib", calibration_scores=cal)
    online = load_anomaly_model(path)
    offline = load_anomaly_model(path)
    features = FeatureVector(tuple(float(x) for x in data[0]))
    assert online.anomaly_score(features) == offline.anomaly_score(features)
    # And it matches the pure calibration helper on the same raw score.
    raw = online.raw_score(features)
    assert online.anomaly_score(features) == pytest.approx(calibrate_raw_score(raw, cal))


def test_empty_model_wrapper() -> None:
    model = AnomalyModel()
    assert model.anomaly_score(_vector(1, 1, 1, 1, 1, 1)) == 0.0


def test_old_artifact_without_feature_stats_still_loads(tmp_path: Path) -> None:
    rng = np.random.default_rng(2)
    data = rng.normal(size=(80, 6))
    estimator = IsolationForest(random_state=2).fit(data)
    cal = np.sort(-estimator.decision_function(data))
    path = save_anomaly_model(estimator, tmp_path / "old.joblib", calibration_scores=cal)
    model = load_anomaly_model(path)
    assert model.is_ready
    assert model.feature_means is None
    assert model.feature_stds is None
    score = model.anomaly_score(FeatureVector(tuple(float(x) for x in data[0])))
    assert 0.0 <= score <= 1.0


def test_feature_stats_round_trip(tmp_path: Path) -> None:
    rng = np.random.default_rng(3)
    data = rng.normal(size=(80, 6))
    estimator = IsolationForest(random_state=3).fit(data)
    cal = np.sort(-estimator.decision_function(data))
    means = data.mean(axis=0)
    stds = data.std(axis=0)
    path = save_anomaly_model(
        estimator,
        tmp_path / "stats.joblib",
        calibration_scores=cal,
        feature_means=means,
        feature_stds=stds,
    )
    model = load_anomaly_model(path)
    assert model.feature_means is not None
    assert len(model.feature_means) == 6


def test_loaded_forest_scores_with_one_job(tmp_path: Path) -> None:
    rng = np.random.default_rng(4)
    data = rng.normal(size=(80, 6))
    estimator = IsolationForest(random_state=4, n_jobs=-1).fit(data)
    cal = np.sort(-estimator.decision_function(data))
    path = save_anomaly_model(estimator, tmp_path / "jobs.joblib", calibration_scores=cal)
    model = load_anomaly_model(path)
    assert model._estimator is not None
    assert model._estimator.n_jobs == 1
