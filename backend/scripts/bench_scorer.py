"""Print IsolationForest score time for the sklearn path and the fast scorer."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest

from app.ml.fast_scorer import FastIsolationScorer
from app.ml.model import load_anomaly_model


def _time_calls(fn: object, row: np.ndarray, n: int) -> float:
    for _ in range(20):
        fn(row)  # type: ignore[operator]
    started = time.perf_counter()
    for _ in range(n):
        fn(row)  # type: ignore[operator]
    return (time.perf_counter() - started) / n * 1000.0


def _resolve_model(raw: str) -> Path:
    path = Path(raw)
    if path.is_file():
        return path
    here = Path(__file__).resolve()
    for candidate in (
        here.parents[1] / "models" / "isolation_forest.joblib",
        here.parents[2] / "models" / "isolation_forest.joblib",
    ):
        if candidate.is_file():
            return candidate
    return path


def _stand_in_forest() -> IsolationForest:
    rng = np.random.default_rng(0)
    estimator = IsolationForest(n_estimators=200, random_state=0, n_jobs=1).fit(
        rng.normal(size=(256, 6))
    )
    estimator.n_jobs = 1
    return estimator


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="models/isolation_forest.joblib")
    parser.add_argument("--n", type=int, default=400)
    args = parser.parse_args()
    path = _resolve_model(args.model)
    row = np.array([0.2, 120.0, 3.5, 0.4, 0.0, 1.0], dtype=float)
    estimator = None
    if path.is_file():
        estimator = load_anomaly_model(path)._estimator
        if estimator is None:
            print(f"could not load {path}; fitting a stand-in forest", flush=True)
    if estimator is None:
        estimator = _stand_in_forest()
    scorer = FastIsolationScorer(estimator)
    sklearn_ms = _time_calls(lambda x: estimator.decision_function([x.tolist()])[0], row, args.n)
    fast_ms = _time_calls(lambda x: scorer.decision_function(x), row, args.n)
    print(f"sklearn_ms {sklearn_ms:.4f}")
    print(f"fast_ms {fast_ms:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
