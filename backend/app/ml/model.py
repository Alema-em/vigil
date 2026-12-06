"""Load and score with a calibrated IsolationForest."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from app.ml.calibration import calibrate_raw_score, raw_from_decision
from app.ml.features import FEATURE_NAMES, FeatureVector

logger = logging.getLogger(__name__)

DEFAULT_MODEL_PATH = Path("models/isolation_forest.joblib")


class AnomalyModel:
    """Thin wrapper. Missing or unloadable models score every transaction as 0.0."""

    def __init__(
        self,
        estimator: Any | None = None,
        *,
        calibration_scores: np.ndarray | None = None,
        path: Path | None = None,
    ) -> None:
        self._estimator = estimator
        self._calibration = (
            np.asarray(calibration_scores, dtype=float)
            if calibration_scores is not None and len(calibration_scores) > 0
            else None
        )
        if self._calibration is not None:
            self._calibration.sort()
        self._path = path

    @property
    def is_ready(self) -> bool:
        return self._estimator is not None and self._calibration is not None

    @property
    def calibration_scores(self) -> np.ndarray | None:
        return None if self._calibration is None else self._calibration.copy()

    def raw_score(self, features: FeatureVector) -> float:
        """Uncalibrated anomaly strength: -decision_function."""
        if self._estimator is None:
            return 0.0
        if len(features.values) != len(FEATURE_NAMES):
            raise ValueError(f"expected {len(FEATURE_NAMES)} features, got {len(features.values)}")
        decision = float(self._estimator.decision_function([features.as_list()])[0])
        return raw_from_decision(decision)

    def anomaly_score(self, features: FeatureVector) -> float:
        """Return a calibrated anomaly score in [0, 1]. Higher means more anomalous."""
        if self._estimator is None or self._calibration is None:
            return 0.0
        return calibrate_raw_score(self.raw_score(features), self._calibration)


def load_anomaly_model(path: Path | str | None = None) -> AnomalyModel:
    """Load a joblib model from disk. Missing file → empty model that scores 0."""
    model_path = Path(path) if path is not None else DEFAULT_MODEL_PATH
    if not model_path.exists():
        logger.warning("anomaly model not found at %s; scoring every tx as 0.0", model_path)
        return AnomalyModel(path=model_path)
    try:
        payload = joblib.load(model_path)
        if not isinstance(payload, dict) or "model" not in payload:
            raise ValueError("model file must be a dict with a 'model' key")
        estimator = payload["model"]
        feature_names = payload.get("feature_names")
        if feature_names is not None and tuple(feature_names) != FEATURE_NAMES:
            raise ValueError(f"model feature names {feature_names!r} != {FEATURE_NAMES!r}")
        calibration = payload.get("calibration_scores")
        if calibration is None or len(calibration) == 0:
            logger.warning(
                "model at %s has no calibration_scores; scoring every tx as 0.0", model_path
            )
            return AnomalyModel(path=model_path)
        logger.info(
            "loaded anomaly model from %s (%d calibration scores)",
            model_path,
            len(calibration),
        )
        return AnomalyModel(estimator, calibration_scores=calibration, path=model_path)
    except Exception:
        logger.exception("failed to load anomaly model from %s; scoring as 0.0", model_path)
        return AnomalyModel(path=model_path)


def save_anomaly_model(
    estimator: Any,
    path: Path | str,
    *,
    calibration_scores: Sequence[float] | np.ndarray,
) -> Path:
    model_path = Path(path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    scores = np.asarray(list(calibration_scores), dtype=float)
    scores.sort()
    joblib.dump(
        {
            "model": estimator,
            "feature_names": list(FEATURE_NAMES),
            "calibration_scores": scores,
            "mapping": {"p99": 0.5, "p999": 0.9},
        },
        model_path,
    )
    return model_path
