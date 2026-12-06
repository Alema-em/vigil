"""Calibration helper edge cases."""

import numpy as np
import pytest

from app.ml.calibration import calibrate_raw_score, percentile_rank, percentile_to_anomaly


def test_percentile_rank_empty_reference() -> None:
    assert percentile_rank(1.0, []) == 0.0


def test_percentile_rank_midpoint() -> None:
    ref = [0.0, 1.0, 2.0, 3.0]
    assert percentile_rank(1.5, ref) == pytest.approx(0.5)
    assert percentile_rank(-1.0, ref) == pytest.approx(0.0)
    assert percentile_rank(10.0, ref) == pytest.approx(1.0)


def test_calibrate_raw_score_uses_reference_tail() -> None:
    ref = np.linspace(0.0, 1.0, 1001)
    # 99th percentile of uniform [0,1] is 0.99 → anomaly 0.5
    assert calibrate_raw_score(0.99, ref) == pytest.approx(0.5, abs=0.02)
    assert calibrate_raw_score(0.0, ref) < 0.1
    assert calibrate_raw_score(1.0, ref) == pytest.approx(1.0, abs=0.05)


def test_percentile_to_anomaly_is_monotonic() -> None:
    points = [0.0, 0.5, 0.99, 0.995, 0.999, 1.0]
    scores = [percentile_to_anomaly(p) for p in points]
    assert scores == sorted(scores)
