"""Optional per-stage ingest timings, enabled with VIGIL_TIMING=1."""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict

logger = logging.getLogger(__name__)

STAGES = (
    "validate",
    "db_flush",
    "rules",
    "features",
    "ml_score",
    "db_commit",
    "publish",
)

_ENABLED = False
_SAMPLES: dict[str, list[float]] = defaultdict(list)
_REPORT_EVERY_S = 10.0
_last_report = 0.0


def configure(enabled: bool) -> None:
    global _ENABLED, _last_report
    _ENABLED = enabled
    _SAMPLES.clear()
    _last_report = time.perf_counter()


def enabled() -> bool:
    return _ENABLED


def record(stage: str, elapsed_ms: float) -> None:
    if not _ENABLED:
        return
    _SAMPLES[stage].append(elapsed_ms)
    _maybe_report()


def snapshot() -> dict[str, dict[str, float]]:
    """Return count and p50 milliseconds per stage."""
    out: dict[str, dict[str, float]] = {}
    for stage in STAGES:
        values = _SAMPLES.get(stage, [])
        out[stage] = {
            "count": float(len(values)),
            "p50_ms": _p50(values),
        }
    return out


def reset() -> None:
    _SAMPLES.clear()


class StageClock:
    """Marks successive ingest stages with time.perf_counter."""

    def __init__(self) -> None:
        self._mark = time.perf_counter()

    def split(self, stage: str) -> None:
        now = time.perf_counter()
        record(stage, (now - self._mark) * 1000.0)
        self._mark = now

    def mark(self) -> None:
        """Reset the stage clock without recording a sample."""
        self._mark = time.perf_counter()


def _p50(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(0.50 * len(ordered)))
    return ordered[rank - 1]


def _maybe_report() -> None:
    global _last_report
    now = time.perf_counter()
    if now - _last_report < _REPORT_EVERY_S:
        return
    _last_report = now
    parts = []
    for stage in STAGES:
        values = _SAMPLES.get(stage, [])
        if values:
            parts.append(f"{stage}={_p50(values):.3f}ms n={len(values)}")
    if parts:
        logger.info("ingest timing p50: %s", " ".join(parts))
