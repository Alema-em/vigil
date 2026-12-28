"""Supervised reference model (HistGradientBoostingClassifier).

Production stays unsupervised. This baseline shows the ceiling when labels exist.
Features: the six ML features plus the four rule scores. Never uses episode_id,
pattern or ring_id. Episode-aware chronological split: an episode belongs entirely
to train or eval based on its first transaction's timestamp.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

from app.db import GroundTruthRow, RuleResultRow, TransactionRow
from app.ml.features import FEATURE_NAMES, features_from_history
from app.models import Transaction

RULE_FEATURE_NAMES: tuple[str, ...] = (
    "rule_velocity",
    "rule_geo",
    "rule_amount",
    "rule_shared_device",
)
SUPERVISED_FEATURE_NAMES: tuple[str, ...] = FEATURE_NAMES + RULE_FEATURE_NAMES


@dataclass(frozen=True, slots=True)
class SupervisedSplit:
    train_x: np.ndarray
    train_y: np.ndarray
    eval_x: np.ndarray
    eval_y: np.ndarray
    eval_ids: list[UUID]


def _to_tx(row: TransactionRow) -> Transaction:
    return Transaction.model_validate(row)


def _rule_score_map(
    results: Sequence[RuleResultRow],
) -> dict[UUID, dict[str, float]]:
    scores: dict[UUID, dict[str, float]] = defaultdict(dict)
    for row in results:
        scores[row.transaction_id][row.name] = float(row.score if row.triggered else 0.0)
    return scores


def episode_start_times(
    truth: dict[UUID, GroundTruthRow],
    txs_by_id: dict[UUID, TransactionRow],
) -> dict[str, datetime]:
    starts: dict[str, datetime] = {}
    for tx_id, label in truth.items():
        if not label.is_fraud or not label.episode_id:
            continue
        row = txs_by_id.get(tx_id)
        if row is None:
            continue
        prev = starts.get(label.episode_id)
        if prev is None or row.timestamp < prev:
            starts[label.episode_id] = row.timestamp
    return starts


def build_supervised_split(
    rows: Sequence[TransactionRow],
    truth: dict[UUID, GroundTruthRow],
    results: Sequence[RuleResultRow],
    *,
    train_end: datetime,
) -> SupervisedSplit:
    """Build train/eval matrices with episode-aware chronological split."""
    txs_by_id = {row.id: row for row in rows}
    starts = episode_start_times(truth, txs_by_id)
    rule_scores = _rule_score_map(results)

    by_account: dict[str, list[Transaction]] = defaultdict(list)
    by_card: dict[str, list[Transaction]] = defaultdict(list)

    train_x: list[list[float]] = []
    train_y: list[int] = []
    eval_x: list[list[float]] = []
    eval_y: list[int] = []
    eval_ids: list[UUID] = []

    for row in rows:
        tx = _to_tx(row)
        features = features_from_history(tx, by_account[tx.account_id], by_card[tx.card_id])
        by_account[tx.account_id].append(tx)
        by_card[tx.card_id].append(tx)

        label = truth.get(row.id)
        if label is None:
            continue
        scores = rule_scores.get(row.id, {})
        vector = features.as_list() + [
            scores.get("velocity", 0.0),
            scores.get("geo", 0.0),
            scores.get("amount", 0.0),
            scores.get("shared_device", 0.0),
        ]
        y = 1 if label.is_fraud else 0

        if label.is_fraud and label.episode_id:
            start = starts.get(label.episode_id, row.timestamp)
            in_train = start < train_end
        else:
            in_train = row.timestamp < train_end

        if in_train:
            # Only use train-window rows whose episode (if any) started in train.
            if row.timestamp >= train_end:
                continue
            train_x.append(vector)
            train_y.append(y)
        else:
            if row.timestamp < train_end:
                continue
            eval_x.append(vector)
            eval_y.append(y)
            eval_ids.append(row.id)

    if not train_x or not eval_x:
        raise RuntimeError("supervised split produced an empty train or eval set")
    if len(set(train_y)) < 2:
        raise RuntimeError("supervised train set needs both classes")

    return SupervisedSplit(
        train_x=np.asarray(train_x, dtype=float),
        train_y=np.asarray(train_y, dtype=int),
        eval_x=np.asarray(eval_x, dtype=float),
        eval_y=np.asarray(eval_y, dtype=int),
        eval_ids=eval_ids,
    )


def fit_supervised(split: SupervisedSplit, *, seed: int = 42) -> HistGradientBoostingClassifier:
    model = HistGradientBoostingClassifier(
        max_depth=6,
        learning_rate=0.05,
        max_iter=200,
        random_state=seed,
    )
    model.fit(split.train_x, split.train_y)
    return model


def supervised_scores(
    model: HistGradientBoostingClassifier, split: SupervisedSplit
) -> dict[UUID, float]:
    proba = model.predict_proba(split.eval_x)
    # Column 1 is P(fraud).
    fraud_col = 1 if model.classes_.tolist() == [0, 1] else int(np.where(model.classes_ == 1)[0][0])
    return {
        tx_id: float(score)
        for tx_id, score in zip(split.eval_ids, proba[:, fraud_col], strict=True)
    }
