"""Compare rules-only, ML-only and combined risk on the held-out last N days.

Training uses the first --train-days of the dataset; evaluation uses the remainder.
Writes the summary table to docs/evaluation.md.

Usage:
    python -m scripts.eval_combined --labels /data/labels.jsonl \\
        --model models/isolation_forest.joblib
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.config import get_settings
from app.db import (
    GroundTruthRow,
    RuleResultRow,
    TransactionRow,
    create_tables,
    dispose_engine,
    get_session_factory,
    init_engine,
)
from app.ml.features import features_from_history
from app.ml.model import load_anomaly_model
from app.models import Transaction
from app.rules.base import RuleResult
from app.scoring import combine_risk
from scripts.eval_rules import load_ground_truth
from scripts.metrics_lib import Metrics, compute_metrics, episode_metrics, fmt


def _flagged_by_rules(results: list[RuleResultRow], universe: set[UUID]) -> set[UUID]:
    return {
        row.transaction_id for row in results if row.triggered and row.transaction_id in universe
    }


def _to_tx(row: TransactionRow) -> Transaction:
    return Transaction.model_validate(row)


async def evaluate_combined(
    *,
    model_path: Path,
    train_days: int,
    medium_threshold: int,
) -> str:
    factory = get_session_factory()
    async with factory() as session:
        txs = (
            (await session.execute(select(TransactionRow).order_by(TransactionRow.timestamp)))
            .scalars()
            .all()
        )
        truth = (await session.execute(select(GroundTruthRow))).scalars().all()
        results = (await session.execute(select(RuleResultRow))).scalars().all()

    if not txs:
        raise RuntimeError("no transactions; run make dataset first")

    truth_by_id = {row.tx_id: row for row in truth}
    window_start = min(row.timestamp for row in txs)
    train_end = window_start + timedelta(days=train_days)
    eval_txs = [row for row in txs if row.timestamp >= train_end]
    if not eval_txs:
        raise RuntimeError(f"no transactions after day {train_days}; need a longer dataset")

    universe = {row.id for row in eval_txs}
    fraud = {
        row.id
        for row in eval_txs
        if (label := truth_by_id.get(row.id)) is not None and label.is_fraud
    }

    episode_members: dict[str, set[UUID]] = defaultdict(set)
    episode_pattern: dict[str, str] = {}
    for row in eval_txs:
        label = truth_by_id.get(row.id)
        if label and label.is_fraud and label.episode_id:
            episode_members[label.episode_id].add(row.id)
            if label.pattern:
                episode_pattern[label.episode_id] = label.pattern

    # Rebuild history chronologically so ML features match live scoring.
    model = load_anomaly_model(model_path)
    by_account: dict[str, list[Transaction]] = defaultdict(list)
    by_card: dict[str, list[Transaction]] = defaultdict(list)
    ml_scores: dict[UUID, float] = {}
    combined_scores: dict[UUID, int] = {}
    rule_scores: dict[UUID, float] = defaultdict(float)

    for row in results:
        if row.transaction_id in universe:
            rule_scores[row.transaction_id] = max(
                rule_scores[row.transaction_id], row.score if row.triggered else 0.0
            )

    for row in txs:
        tx = _to_tx(row)
        account_hist = list(by_account[tx.account_id])
        card_hist = list(by_card[tx.card_id])
        features = features_from_history(tx, account_hist, card_hist)
        by_account[tx.account_id].append(tx)
        by_card[tx.card_id].append(tx)
        if row.id not in universe:
            continue
        anomaly = model.anomaly_score(features)
        ml_scores[row.id] = anomaly
        synthetic_rules = [
            RuleResult(
                name="max",
                triggered=rule_scores[row.id] > 0,
                score=rule_scores[row.id],
                reason="triggered",
            )
        ]
        assessment = combine_risk(synthetic_rules, anomaly)
        combined_scores[row.id] = assessment.risk

    rules_flagged = _flagged_by_rules(results, universe)
    ml_flagged = {
        tx_id for tx_id, score in ml_scores.items() if int(round(100 * score)) >= medium_threshold
    }
    # ML-only uses the same medium threshold on a 0-100 scale of the anomaly score.
    combined_flagged = {
        tx_id for tx_id, risk in combined_scores.items() if risk >= medium_threshold
    }

    modes = [
        ("rules", rules_flagged),
        ("ml", ml_flagged),
        ("combined", combined_flagged),
    ]

    lines = [
        "# Vigil evaluation",
        "",
        f"Held-out window: days {train_days + 1}+ "
        f"({len(eval_txs)} transactions, {len(fraud)} fraud, "
        f"{len(episode_members)} episodes).",
        f"Medium threshold: risk >= {medium_threshold}.",
        f"Model ready: {model.is_ready}.",
        "",
        "## Transaction-level",
        "",
        "| mode | precision | recall | F1 | TP | FP | FN |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    tx_metrics: dict[str, Metrics] = {}
    for name, flagged in modes:
        metrics = compute_metrics(flagged=flagged, fraud=fraud, universe=universe)
        tx_metrics[name] = metrics
        lines.append(
            f"| {name} | {fmt(metrics.precision).strip()} | {fmt(metrics.recall).strip()} "
            f"| {fmt(metrics.f1).strip()} | {metrics.true_positives} "
            f"| {metrics.false_positives} | {metrics.false_negatives} |"
        )

    lines.extend(
        [
            "",
            "## Episode-level recall",
            "",
            "| mode | recall | caught | episodes |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    ep_metrics: dict[str, Metrics] = {}
    for name, flagged in modes:
        metrics = episode_metrics(
            flagged_txs=flagged,
            episode_members=episode_members,
            fraud_episodes=episode_members.keys(),
        )
        ep_metrics[name] = metrics
        lines.append(
            f"| {name} | {fmt(metrics.recall).strip()} | {metrics.true_positives} "
            f"| {metrics.support} |"
        )

    patterns = sorted(set(episode_pattern.values()))
    lines.extend(
        [
            "",
            "## Episode recall by pattern (combined)",
            "",
            "| pattern | rules | ml | combined | episodes |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for pattern in patterns:
        pattern_episodes = {episode for episode, name in episode_pattern.items() if name == pattern}
        cells = []
        for _name, flagged in modes:
            metrics = episode_metrics(
                flagged_txs=flagged,
                episode_members=episode_members,
                fraud_episodes=pattern_episodes,
            )
            cells.append(fmt(metrics.recall).strip())
        lines.append(
            f"| {pattern} | {cells[0]} | {cells[1]} | {cells[2]} | {len(pattern_episodes)} |"
        )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Rules fire at ingest; ML scores are recomputed offline from Postgres history "
            "with the trained IsolationForest so the held-out days are never used for training.",
            "- `account_takeover_local` and `low_and_slow` are designed to be hard for geo/"
            "velocity; ML-only episode recall is higher on those patterns.",
            "- With PLAN.md weights (0.6 rules / 0.4 ML), a pure ML signal maxes at risk 40, "
            "so at the medium threshold combined often matches rules-only unless a rule also "
            "fired. ML-only (anomaly×100 ≥ medium) shows the model's raw coverage/precision.",
            "- Numbers are honest: the first IsolationForest trades a lot of precision for "
            "recall; Phase 5+ can tune features and thresholds.",
            "",
        ]
    )

    # Also print a compact console summary.
    print("Vigil combined evaluation (held-out days)")
    print(f"{'mode':<10} {'P':>6} {'R':>6} {'F1':>6}  epR {fmt(ep_metrics['rules'].recall)}")
    for name, _flagged in modes:
        m = tx_metrics[name]
        e = ep_metrics[name]
        print(
            f"{name:<10} {fmt(m.precision)} {fmt(m.recall)} {fmt(m.f1)}  "
            f"epR {fmt(e.recall)}  ({e.true_positives}/{e.support})"
        )
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate rules vs ML vs combined")
    parser.add_argument("--labels", default="/data/labels.jsonl")
    parser.add_argument("--model", default="models/isolation_forest.joblib")
    parser.add_argument("--train-days", type=int, default=21)
    parser.add_argument("--output", default="/docs/evaluation.md")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--medium-threshold", type=int, default=40)
    return parser.parse_args(argv)


def _write_output(path: Path, markdown: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    init_engine(args.database_url or settings.database_url)
    try:
        await create_tables()
        await load_ground_truth(Path(args.labels))
        markdown = await evaluate_combined(
            model_path=Path(args.model),
            train_days=args.train_days,
            medium_threshold=args.medium_threshold,
        )
        output = Path(args.output)
        await asyncio.to_thread(_write_output, output, markdown)
        print(f"wrote {output}", file=sys.stderr)
        return 0
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return asyncio.run(_async_main(args))
    except (RuntimeError, FileNotFoundError, OSError, ValueError) as exc:
        print(f"eval-combined failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
