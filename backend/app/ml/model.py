"""Load and score with a trained IsolationForest."""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

import joblib

from app.ml.features import FEATURE_NAMES, FeatureVector

logger = logging.getLogger(__name__)

DEFAULT_MODEL_PATH = Path("models/isolation_forest.joblib")

# IsolationForest.decision_function: higher = more normal, typically around [-0.5, 0.5].
# anomaly_score = sigmoid(-STEEPNESS * decision) so decision 0 → 0.5, negative → toward 1.
_STEEPNESS = 5.0


class AnomalyModel:
    """Thin wrapper. Missing or unloadable models score every transaction as 0.0."""

    def __init__(self, estimator: Any | None = None, *, path: Path | None = None) -> None:
        self._estimator = estimator
        self._path = path

    @property
    def is_ready(self) -> bool:
        return self._estimator is not None

    def anomaly_score(self, features: FeatureVector) -> float:
        """Return an anomaly score in [0, 1]. Higher means more anomalous."""
        if self._estimator is None:
            return 0.0
        if len(features.values) != len(FEATURE_NAMES):
            raise ValueError(f"expected {len(FEATURE_NAMES)} features, got {len(features.values)}")
        decision = float(self._estimator.decision_function([features.as_list()])[0])
        return _decision_to_anomaly(decision)


def _decision_to_anomaly(decision: float) -> float:
    """Map IsolationForest decision_function to [0, 1] anomaly.

    decision_function is higher for normal points. Negating and passing through a
    logistic centered at 0 sends clear inliers toward 0 and outliers toward 1.
    """
    score = 1.0 / (1.0 + math.exp(_STEEPNESS * decision))
    return min(1.0, max(0.0, score))


def load_anomaly_model(path: Path | str | None = None) -> AnomalyModel:
    """Load a joblib model from disk. Missing file → empty model that scores 0."""
    model_path = Path(path) if path is not None else DEFAULT_MODEL_PATH
    if not model_path.exists():
        logger.warning("anomaly model not found at %s; scoring every tx as 0.0", model_path)
        return AnomalyModel(path=model_path)
    try:
        payload = joblib.load(model_path)
        estimator = payload["model"] if isinstance(payload, dict) else payload
        feature_names = payload.get("feature_names") if isinstance(payload, dict) else None
        if feature_names is not None and tuple(feature_names) != FEATURE_NAMES:
            raise ValueError(f"model feature names {feature_names!r} != {FEATURE_NAMES!r}")
        logger.info("loaded anomaly model from %s", model_path)
        return AnomalyModel(estimator, path=model_path)
    except Exception:
        logger.exception("failed to load anomaly model from %s; scoring as 0.0", model_path)
        return AnomalyModel(path=model_path)


def save_anomaly_model(estimator: Any, path: Path | str) -> Path:
    model_path = Path(path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": estimator, "feature_names": list(FEATURE_NAMES)}, model_path)
    return model_path
