"""Map IsolationForest raw scores to calibrated anomaly scores in [0, 1].

Raw score = -decision_function (higher = more anomalous).

Calibration uses an empirical CDF over NORMAL transactions held out from the
forest's training window (days 15–21 when the forest is fit on days 1–14). The
sorted reference scores are saved next to the model.

Percentile → anomaly mapping (piecewise linear):

  p = 0.00 → 0.00
  p = 0.99 → 0.50   (99th percentile of validation normals)
  p = 0.999 → 0.90  (99.9th percentile)
  p = 1.00 → 1.00

So only the extreme upper tail of normal traffic reaches medium-or-higher risk
when used alone under the noisy-or formula (ml_signal = 0.6 * anomaly).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

# Anchor points for the percentile → anomaly curve.
_P99 = 0.99
_P999 = 0.999
_A_AT_P99 = 0.5
_A_AT_P999 = 0.9


def raw_from_decision(decision: float) -> float:
    """Higher raw score means more anomalous."""
    return -float(decision)


def percentile_rank(raw: float, reference: Sequence[float] | np.ndarray) -> float:
    """Empirical CDF of `raw` against sorted (or unsorted) reference scores."""
    if len(reference) == 0:
        return 0.0
    ref = reference if isinstance(reference, np.ndarray) else np.asarray(reference, dtype=float)
    # Fraction of reference scores strictly below raw, plus half the ties.
    below = float(np.searchsorted(ref, raw, side="left"))
    above = float(np.searchsorted(ref, raw, side="right"))
    return (below + above) / (2.0 * len(ref))


def percentile_to_anomaly(percentile: float) -> float:
    """Map an empirical percentile in [0, 1] to an anomaly score in [0, 1]."""
    p = min(1.0, max(0.0, float(percentile)))
    if p <= _P99:
        return _A_AT_P99 * (p / _P99)
    if p <= _P999:
        return _A_AT_P99 + (_A_AT_P999 - _A_AT_P99) * ((p - _P99) / (_P999 - _P99))
    return _A_AT_P999 + (1.0 - _A_AT_P999) * ((p - _P999) / (1.0 - _P999))


def calibrate_raw_score(raw: float, reference: Sequence[float] | np.ndarray) -> float:
    """Full pipeline: raw score → percentile vs reference → anomaly in [0, 1]."""
    if len(reference) == 0 or not math.isfinite(raw):
        return 0.0
    return percentile_to_anomaly(percentile_rank(raw, reference))
