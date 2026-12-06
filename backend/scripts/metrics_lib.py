"""Shared precision/recall helpers for rule and combined evaluation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Metrics:
    precision: float | None
    recall: float | None
    f1: float | None
    true_positives: int
    false_positives: int
    false_negatives: int
    support: int


def safe_div(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def compute_metrics(
    *,
    flagged: set[UUID],
    fraud: set[UUID],
    universe: set[UUID] | None = None,
) -> Metrics:
    if universe is None:
        universe = fraud | flagged
    tp = len(fraud & flagged & universe)
    fp = len((flagged - fraud) & universe)
    fn = len((fraud - flagged) & universe)
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    if precision is None or recall is None or precision + recall == 0:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return Metrics(
        precision=precision,
        recall=recall,
        f1=f1,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        support=len(fraud & universe),
    )


def episode_metrics(
    *,
    flagged_txs: set[UUID],
    episode_members: dict[str, set[UUID]],
    fraud_episodes: Iterable[str],
) -> Metrics:
    """An episode is caught if any of its transactions is flagged."""
    fraud_set = set(fraud_episodes)
    caught = {episode for episode in fraud_set if episode_members.get(episode, set()) & flagged_txs}
    # Precision at episode level is not well-defined without "flagged episodes"
    # from normal traffic; report recall-focused metrics (FP=0 by construction).
    return Metrics(
        precision=None,
        recall=safe_div(len(caught), len(fraud_set)),
        f1=None,
        true_positives=len(caught),
        false_positives=0,
        false_negatives=len(fraud_set) - len(caught),
        support=len(fraud_set),
    )


def fmt(value: float | None) -> str:
    if value is None:
        return "  n/a"
    return f"{value:6.3f}"
