"""Parity and fallback tests for the vectorized IsolationForest scorer."""

from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import IsolationForest

from app.ml.fast_scorer import FastIsolationScorer, try_build_fast_scorer
from app.ml.features import FeatureVector
from app.ml.model import AnomalyModel, load_anomaly_model, save_anomaly_model


def _real_model_path() -> Path | None:
    here = Path(__file__).resolve()
    candidates = (
        here.parents[2] / "models" / "isolation_forest.joblib",
        here.parents[1] / "models" / "isolation_forest.joblib",
        Path("models/isolation_forest.joblib"),
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _fit_forest(seed: int = 0, n: int = 256) -> IsolationForest:
    rng = np.random.default_rng(seed)
    data = rng.normal(size=(n, 6))
    return IsolationForest(
        n_estimators=200,
        max_samples="auto",
        contamination="auto",
        random_state=seed,
        n_jobs=1,
    ).fit(data)


def _edge_rows(rng: np.random.Generator, n: int) -> np.ndarray:
    rows = rng.normal(size=(n, 6))
    rows[0] = 0.0
    rows[1] = 1e6
    rows[2] = -1e6
    rows[3] = np.array([0.0, -0.0, 1e-12, -1e-12, 50.0, -50.0])
    rows[4] = np.array([1e9, -1e9, 1e9, -1e9, 0.0, 1.0])
    return rows


def test_fast_scorer_matches_sklearn_on_ten_thousand_rows() -> None:
    forest = _fit_forest()
    scorer = FastIsolationScorer(forest)
    rng = np.random.default_rng(11)
    rows = _edge_rows(rng, 10_000)
    expected = forest.decision_function(rows)
    for i, row in enumerate(rows):
        got = scorer.decision_function(tuple(float(x) for x in row))
        assert got == pytest.approx(float(expected[i]), abs=1e-9)


def test_fast_scorer_matches_subsampled_features() -> None:
    rng = np.random.default_rng(2)
    data = rng.normal(size=(200, 6))
    forest = IsolationForest(
        n_estimators=50,
        max_features=3,
        max_samples="auto",
        contamination="auto",
        random_state=2,
        n_jobs=1,
    ).fit(data)
    scorer = FastIsolationScorer(forest)
    probe = rng.normal(size=(200, 6))
    expected = forest.decision_function(probe)
    for i, row in enumerate(probe):
        got = scorer.decision_function(tuple(float(x) for x in row))
        assert got == pytest.approx(float(expected[i]), abs=1e-9)


def test_real_artifact_matches_sklearn_when_present() -> None:
    real_model = _real_model_path()
    if real_model is None:
        pytest.skip("trained model artifact is not on disk")
    model = load_anomaly_model(real_model)
    if model._estimator is None:
        pytest.skip("trained model artifact could not be loaded in this sklearn version")
    assert model._fast is not None
    rng = np.random.default_rng(5)
    rows = _edge_rows(rng, 500)
    expected = model._estimator.decision_function(rows)
    for i, row in enumerate(rows):
        got = model._fast.decision_function(tuple(float(x) for x in row))
        assert got == pytest.approx(float(expected[i]), abs=1e-9)
        raw = model.raw_score(FeatureVector(tuple(float(x) for x in row)))
        assert raw == pytest.approx(-float(expected[i]), abs=1e-9)


def test_unexpected_estimator_falls_back(caplog: pytest.LogCaptureFixture) -> None:
    class Dummy:
        pass

    with caplog.at_level("WARNING"):
        assert try_build_fast_scorer(Dummy()) is None
    assert "fast IsolationForest scorer unavailable" in caplog.text
    model = AnomalyModel(Dummy(), calibration_scores=[0.1, 0.2, 0.3])
    assert model._fast is None


def test_saved_model_uses_fast_path(tmp_path: Path) -> None:
    forest = _fit_forest(seed=3, n=120)
    cal = -forest.decision_function(np.random.default_rng(3).normal(size=(40, 6)))
    path = save_anomaly_model(forest, tmp_path / "m.joblib", calibration_scores=cal)
    model = load_anomaly_model(path)
    assert model._fast is not None
    row = FeatureVector((0.1, 2.0, 3.0, 0.2, 0.0, 1.0))
    sklearn_decision = float(forest.decision_function([list(row.values)])[0])
    assert model.raw_score(row) == pytest.approx(-sklearn_decision, abs=1e-9)
