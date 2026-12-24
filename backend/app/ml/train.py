"""Train a calibrated IsolationForest on normal traffic.

Fit on days 1..fit_days (default 14). Calibrate on held-out normals from
fit_days..train_days (default 15..21). Never calibrate on the fit window.

Usage:
    python -m app.ml.train --labels /data/labels.jsonl --train-days 21 --fit-days 14
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections import defaultdict
from datetime import datetime, timedelta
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
from app.ml.features import FEATURE_NAMES, FeatureVector, features_from_history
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


def iter_feature_rows(
    rows: list[TransactionRow],
    truth: dict[UUID, GroundTruthRow],
    *,
    until: datetime,
) -> list[tuple[TransactionRow, FeatureVector, bool]]:
    """Walk history up to `until` and yield (row, features, is_normal_label)."""
    by_account: dict[str, list[Transaction]] = defaultdict(list)
    by_card: dict[str, list[Transaction]] = defaultdict(list)
    out: list[tuple[TransactionRow, FeatureVector, bool]] = []
    for row in rows:
        if row.timestamp >= until:
            break
        tx = _to_model(row)
        features = features_from_history(tx, by_account[tx.account_id], by_card[tx.card_id])
        by_account[tx.account_id].append(tx)
        by_card[tx.card_id].append(tx)
        label = truth.get(row.id)
        is_normal = label is not None and not label.is_fraud
        out.append((row, features, is_normal))
    return out


async def build_fit_and_calibration(
    *,
    fit_days: int,
    train_days: int,
) -> tuple[np.ndarray, list[FeatureVector], datetime]:
    """Return (fit_matrix, calibration_feature_vectors, window_start)."""
    if fit_days < 1:
        raise ValueError("fit_days must be at least 1")
    if train_days <= fit_days:
        raise ValueError("train_days must be greater than fit_days")

    rows, truth = await _load_rows()
    if not rows:
        raise RuntimeError("no transactions in the database; run make dataset first")

    window_start = min(row.timestamp for row in rows)
    fit_end = window_start + timedelta(days=fit_days)
    train_end = window_start + timedelta(days=train_days)

    fit_vectors: list[list[float]] = []
    for _row, features, is_normal in iter_feature_rows(rows, truth, until=fit_end):
        if is_normal:
            fit_vectors.append(features.as_list())

    if len(fit_vectors) < 50:
        raise RuntimeError(
            f"only {len(fit_vectors)} normal rows in the first {fit_days} days; need more data"
        )

    # Rebuild history through the calibration window so features stay consistent,
    # but only keep normals whose timestamp is in [fit_end, train_end).
    cal_features: list[FeatureVector] = []
    for row, features, is_normal in iter_feature_rows(rows, truth, until=train_end):
        if is_normal and row.timestamp >= fit_end:
            cal_features.append(features)

    if len(cal_features) < 50:
        raise RuntimeError(
            f"only {len(cal_features)} normal calibration rows in days "
            f"{fit_days + 1}..{train_days}; need more data"
        )

    return np.asarray(fit_vectors, dtype=float), cal_features, window_start


def fit_isolation_forest(matrix: np.ndarray, *, seed: int = 42) -> IsolationForest:
    model = IsolationForest(
        n_estimators=200,
        max_samples="auto",
        contamination="auto",
        random_state=seed,
        n_jobs=-1,
    )
    model.fit(matrix)
    return model


def calibration_raw_scores(estimator: IsolationForest, features: list[FeatureVector]) -> np.ndarray:
    matrix = np.asarray([item.as_list() for item in features], dtype=float)
    decisions = estimator.decision_function(matrix)
    return np.sort(-decisions.astype(float))


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    init_engine(args.database_url or settings.database_url)
    try:
        await create_tables()
        if args.labels:
            loaded = await load_ground_truth(Path(args.labels))
            print(f"loaded {loaded} labels from {args.labels}", file=sys.stderr)
        fit_matrix, cal_features, _start = await build_fit_and_calibration(
            fit_days=args.fit_days, train_days=args.train_days
        )
        model = fit_isolation_forest(fit_matrix, seed=args.seed)
        cal_scores = calibration_raw_scores(model, cal_features)
        means = fit_matrix.mean(axis=0)
        stds = np.maximum(fit_matrix.std(axis=0), 1e-6)
        path = save_anomaly_model(
            model,
            args.model,
            calibration_scores=cal_scores,
            feature_means=means,
            feature_stds=stds,
        )
        print(
            f"trained IsolationForest on {len(fit_matrix)} normals "
            f"(days 1..{args.fit_days}); calibrated on {len(cal_scores)} normals "
            f"(days {args.fit_days + 1}..{args.train_days}); "
            f"{len(FEATURE_NAMES)} features → {path}",
            file=sys.stderr,
        )
        return 0
    finally:
        await dispose_engine()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train Vigil's calibrated IsolationForest")
    parser.add_argument("--labels", default="/data/labels.jsonl")
    parser.add_argument("--model", default=str(DEFAULT_MODEL_PATH))
    parser.add_argument("--train-days", type=int, default=21, help="end of labeled train window")
    parser.add_argument(
        "--fit-days",
        type=int,
        default=14,
        help="forest is fit on days 1..fit-days; calibrate on fit-days+1..train-days",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    if args.fit_days < 1:
        parser.error("--fit-days must be at least 1")
    if args.train_days <= args.fit_days:
        parser.error("--train-days must be greater than --fit-days")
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
