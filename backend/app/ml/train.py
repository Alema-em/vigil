"""Train an IsolationForest on normal traffic from the first N simulated days.

Usage:
    python -m app.ml.train --labels /data/labels.jsonl --days 30 --train-days 21
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy import select

from app.config import get_settings
from app.db import (
    GroundTruthRow,
    TransactionRow,
    create_tables,
    dispose_engine,
    get_session_factory,
    init_engine,
)
from app.ml.features import FEATURE_NAMES, features_from_history
from app.ml.model import DEFAULT_MODEL_PATH, save_anomaly_model
from app.models import Transaction
from scripts.eval_rules import load_ground_truth

logger = logging.getLogger(__name__)


async def _load_rows() -> tuple[list[TransactionRow], dict[UUID, GroundTruthRow]]:
    factory = get_session_factory()
    async with factory() as session:
        txs = (
            (await session.execute(select(TransactionRow).order_by(TransactionRow.timestamp)))
            .scalars()
            .all()
        )
        truth_rows = (await session.execute(select(GroundTruthRow))).scalars().all()
    truth = {row.tx_id: row for row in truth_rows}
    return list(txs), truth


def _to_model(row: TransactionRow) -> Transaction:
    return Transaction.model_validate(row)


async def build_training_matrix(
    *,
    train_days: int,
) -> tuple[np.ndarray, int]:
    """Features for normal-labeled transactions in [window_start, window_start + train_days)."""
    rows, truth = await _load_rows()
    if not rows:
        raise RuntimeError("no transactions in the database; run make dataset first")

    window_start = min(row.timestamp for row in rows)
    train_end = window_start + timedelta(days=train_days)

    by_account: dict[str, list[Transaction]] = defaultdict(list)
    by_card: dict[str, list[Transaction]] = defaultdict(list)
    vectors: list[list[float]] = []

    for row in rows:
        tx = _to_model(row)
        if row.timestamp >= train_end:
            # Still need to stop; later days are eval-only.
            break
        label = truth.get(row.id)
        account_hist = list(by_account[tx.account_id])
        card_hist = list(by_card[tx.card_id])
        features = features_from_history(tx, account_hist, card_hist)
        by_account[tx.account_id].append(tx)
        by_card[tx.card_id].append(tx)
        if label is not None and not label.is_fraud:
            vectors.append(features.as_list())

    if len(vectors) < 50:
        raise RuntimeError(
            f"only {len(vectors)} normal training rows in the first "
            f"{train_days} days; need more data"
        )
    return np.asarray(vectors, dtype=float), len(vectors)


def fit_isolation_forest(matrix: np.ndarray, *, seed: int = 42) -> IsolationForest:
    # contamination='auto' lets the forest set an inlier threshold from the data.
    model = IsolationForest(
        n_estimators=200,
        max_samples="auto",
        contamination="auto",
        random_state=seed,
        n_jobs=-1,
    )
    model.fit(matrix)
    return model


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    init_engine(args.database_url or settings.database_url)
    try:
        await create_tables()
        if args.labels:
            loaded = await load_ground_truth(Path(args.labels))
            print(f"loaded {loaded} labels from {args.labels}", file=sys.stderr)
        matrix, count = await build_training_matrix(train_days=args.train_days)
        model = fit_isolation_forest(matrix, seed=args.seed)
        path = save_anomaly_model(model, args.model)
        print(
            f"trained IsolationForest on {count} normal txs "
            f"({len(FEATURE_NAMES)} features) → {path}",
            file=sys.stderr,
        )
        return 0
    finally:
        await dispose_engine()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train Vigil's IsolationForest")
    parser.add_argument("--labels", default="/data/labels.jsonl")
    parser.add_argument("--model", default=str(DEFAULT_MODEL_PATH))
    parser.add_argument("--train-days", type=int, default=21)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    if args.train_days < 1:
        parser.error("--train-days must be at least 1")
    return args


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        return asyncio.run(_async_main(args))
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"train failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
