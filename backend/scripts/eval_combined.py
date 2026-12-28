"""Compare rules, calibrated ML, combined (noisy-or) and a supervised reference.

Training window: days 1..train_days (forest fit on 1..fit_days, calibrate on the rest).
Evaluation: days train_days+1 onward. Writes docs/evaluation.md and docs/pr_curve.png.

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

import numpy as np
from sklearn.metrics import average_precision_score, precision_recall_curve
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
from app.ml.supervised import (
    build_supervised_split,
    fit_supervised,
    supervised_scores,
)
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


def _fpr(metrics: Metrics, normal_count: int) -> float | None:
    if normal_count <= 0:
        return None
    return metrics.false_positives / normal_count


def _threshold_at_fpr(
    scores: dict[UUID, float],
    fraud: set[UUID],
    normals: set[UUID],
    target_fpr: float,
) -> float:
    """Lowest score such that FP/|normals| <= target_fpr (sweeping from high to low)."""
    if not normals:
        return 1.0
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    fp = 0
    last_score = 1.0
    for tx_id, score in ordered:
        if tx_id in normals:
            fp += 1
        fpr = fp / len(normals)
        if fpr > target_fpr:
            return last_score
        last_score = score
    return 0.0


def _metrics_at_score_threshold(
    scores: dict[UUID, float],
    fraud: set[UUID],
    universe: set[UUID],
    threshold: float,
) -> Metrics:
    flagged = {tx_id for tx_id, score in scores.items() if score >= threshold and tx_id in universe}
    return compute_metrics(flagged=flagged, fraud=fraud, universe=universe)


def _write_pr_curve(
    y_true: np.ndarray,
    y_score: np.ndarray,
    path: Path,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    precision, recall, _ = precision_recall_curve(y_true, y_score)
    ap = average_precision_score(y_true, y_score)
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    ax.plot(recall, precision, color="#1f4e79", lw=2, label=f"ML-only (AP={ap:.3f})")
    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")
    ax.set_title("Precision–recall (held-out days, calibrated IsolationForest)")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.05)
    ax.grid(True, alpha=0.3)
    ax.legend(loc="lower left")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


async def evaluate_combined(
    *,
    model_path: Path,
    train_days: int,
    medium_threshold: int,
    pr_curve_path: Path,
) -> str:
    factory = get_session_factory()
    async with factory() as session:
        txs = (
            (await session.execute(select(TransactionRow).order_by(TransactionRow.timestamp)))
            .scalars()
            .all()
        )
        truth_rows = (await session.execute(select(GroundTruthRow))).scalars().all()
        results = (await session.execute(select(RuleResultRow))).scalars().all()

    if not txs:
        raise RuntimeError("no transactions; run make dataset first")

    truth_by_id = {row.tx_id: row for row in truth_rows}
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
    normals = universe - fraud
    normal_count = len(normals)

    episode_members: dict[str, set[UUID]] = defaultdict(set)
    episode_pattern: dict[str, str] = {}
    ring_episodes: set[str] = set()
    for row in eval_txs:
        label = truth_by_id.get(row.id)
        if label and label.is_fraud and label.episode_id:
            episode_members[label.episode_id].add(row.id)
            if label.pattern:
                episode_pattern[label.episode_id] = label.pattern
            if label.ring_id or label.pattern == "fraud_ring":
                ring_episodes.add(label.episode_id)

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

    # Supervised reference on the same held-out ids (episode-aware split).
    split = build_supervised_split(txs, truth_by_id, results, train_end=train_end)
    supervised_model = fit_supervised(split)
    supervised = supervised_scores(supervised_model, split)
    # Restrict supervised scores to the timestamp holdout universe.
    supervised = {tx_id: score for tx_id, score in supervised.items() if tx_id in universe}

    rules_flagged = _flagged_by_rules(results, universe)
    rules_without_shared = {
        row.transaction_id
        for row in results
        if row.triggered and row.name != "shared_device" and row.transaction_id in universe
    }
    # ML-only at medium: calibrated anomaly mapped through the same risk scale alone
    # (noisy-or with max_rule=0): risk = round(100 * 0.6 * anomaly) >= medium
    # ↔ anomaly >= medium / 60.
    ml_alone_cut = medium_threshold / (100.0 * 0.6)
    ml_flagged = {
        tx_id for tx_id, score in ml_scores.items() if score >= ml_alone_cut and tx_id in universe
    }
    combined_flagged = {
        tx_id for tx_id, risk in combined_scores.items() if risk >= medium_threshold
    }
    # Supervised scores are P(fraud); flag at 0.4 so the medium cut matches a 0–100 scale.
    supervised_flagged = {
        tx_id for tx_id, score in supervised.items() if score >= 0.4 and tx_id in universe
    }

    modes: list[tuple[str, set[UUID]]] = [
        ("rules", rules_flagged),
        ("ml", ml_flagged),
        ("combined", combined_flagged),
        ("supervised", supervised_flagged),
    ]

    lines = [
        "# Vigil evaluation",
        "",
        f"Dataset: 200 accounts × 30 simulated days (seed 7). "
        f"Held-out window: days {train_days + 1}+ "
        f"({len(eval_txs)} transactions, {len(fraud)} fraud, {len(normals)} normal, "
        f"{len(episode_members)} episodes).",
        f"Forest fit on days 1–14 normals; calibrated on days 15–{train_days} normals; "
        f"evaluated on days {train_days + 1}–30.",
        f"Medium threshold: risk >= {medium_threshold} "
        f"(ML-alone cut: anomaly >= {ml_alone_cut:.3f}).",
        f"Calibrated model ready: {model.is_ready}.",
        "",
        "## Transaction-level",
        "",
        "| mode | precision | recall | F1 | FPR (normals) | TP | FP | FN |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    tx_metrics: dict[str, Metrics] = {}
    for name, flagged in modes:
        metrics = compute_metrics(flagged=flagged, fraud=fraud, universe=universe)
        tx_metrics[name] = metrics
        fpr = _fpr(metrics, normal_count)
        lines.append(
            f"| {name} | {fmt(metrics.precision).strip()} | {fmt(metrics.recall).strip()} "
            f"| {fmt(metrics.f1).strip()} | {fmt(fpr).strip()} "
            f"| {metrics.true_positives} | {metrics.false_positives} "
            f"| {metrics.false_negatives} |"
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

    # ML-only operating points at fixed FPR.
    lines.extend(
        [
            "",
            "## ML-only at fixed false-positive rates",
            "",
            "| target FPR | precision | recall | F1 | actual FPR | threshold |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for target in (0.005, 0.01, 0.02):
        threshold = _threshold_at_fpr(ml_scores, fraud, normals, target)
        metrics = _metrics_at_score_threshold(ml_scores, fraud, universe, threshold)
        actual = _fpr(metrics, normal_count)
        lines.append(
            f"| {target:.1%} | {fmt(metrics.precision).strip()} | {fmt(metrics.recall).strip()} "
            f"| {fmt(metrics.f1).strip()} | {fmt(actual).strip()} | {threshold:.4f} |"
        )

    y_true = np.asarray([1 if tx_id in fraud else 0 for tx_id in sorted(universe)], dtype=int)
    y_score = np.asarray([ml_scores.get(tx_id, 0.0) for tx_id in sorted(universe)], dtype=float)
    ap = float(average_precision_score(y_true, y_score)) if y_true.sum() > 0 else 0.0
    lines.extend(["", f"Average precision (ML-only): **{ap:.3f}**.", ""])
    await asyncio.to_thread(_write_pr_curve, y_true, y_score, pr_curve_path)
    lines.extend(
        [
            f"Precision–recall curve: [`docs/{pr_curve_path.name}`]({pr_curve_path.name}).",
            "",
        ]
    )

    patterns = sorted(set(episode_pattern.values()))
    lines.extend(
        [
            "## Episode recall by pattern (rules vs combined)",
            "",
            "| pattern | rules | combined | episodes |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for pattern in patterns:
        pattern_episodes = {episode for episode, name in episode_pattern.items() if name == pattern}
        rule_m = episode_metrics(
            flagged_txs=rules_flagged,
            episode_members=episode_members,
            fraud_episodes=pattern_episodes,
        )
        comb_m = episode_metrics(
            flagged_txs=combined_flagged,
            episode_members=episode_members,
            fraud_episodes=pattern_episodes,
        )
        lines.append(
            f"| {pattern} | {fmt(rule_m.recall).strip()} | {fmt(comb_m.recall).strip()} "
            f"| {len(pattern_episodes)} |"
        )

    ring_with = episode_metrics(
        flagged_txs=rules_flagged,
        episode_members=episode_members,
        fraud_episodes=ring_episodes,
    )
    ring_without = episode_metrics(
        flagged_txs=rules_without_shared,
        episode_members=episode_members,
        fraud_episodes=ring_episodes,
    )
    lines.extend(
        [
            "",
            "## Ring-episode recall",
            "",
            "A ring episode is caught if any of its transactions is flagged. "
            "The second row drops the shared-device rule so the rule's contribution is visible.",
            "",
            "| rules | recall | caught | episodes |",
            "| --- | ---: | ---: | ---: |",
            f"| with shared_device | {fmt(ring_with.recall).strip()} | "
            f"{ring_with.true_positives} | {ring_with.support} |",
            f"| without shared_device | {fmt(ring_without.recall).strip()} | "
            f"{ring_without.true_positives} | {ring_without.support} |",
        ]
    )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- IsolationForest is fit on days 1–14 normals and calibrated on days 15–21 "
            "normals (empirical CDF of −decision_function). The 99th percentile of "
            "validation normals maps to anomaly 0.5; the 99.9th maps to 0.9.",
            "- Combined risk uses noisy-or: "
            "`risk = round(100 * (1 - (1 - max_rule) * (1 - 0.6 * anomaly)))`. "
            "ML alone can reach medium but not high.",
            "- Supervised (HistGradientBoosting on the 6 features + 4 rule scores) is a "
            "labeled reference ceiling, not the production path. See docs/decisions.md.",
            "- Episode split for the supervised model uses each episode's first timestamp "
            "so no fraud sequence straddles the train/eval boundary.",
            "",
        ]
    )

    print("Vigil combined evaluation (held-out days)")
    print(f"{'mode':<12} {'P':>6} {'R':>6} {'F1':>6} {'FPR':>6}  epR")
    for name, _flagged in modes:
        m = tx_metrics[name]
        e = ep_metrics[name]
        print(
            f"{name:<12} {fmt(m.precision)} {fmt(m.recall)} {fmt(m.f1)} "
            f"{fmt(_fpr(m, normal_count))}  "
            f"epR {fmt(e.recall)} ({e.true_positives}/{e.support})"
        )
    print(
        f"ring episodes  with shared_device {fmt(ring_with.recall)} "
        f"({ring_with.true_positives}/{ring_with.support})  "
        f"without {fmt(ring_without.recall)} "
        f"({ring_without.true_positives}/{ring_without.support})"
    )
    print(f"ML average precision: {ap:.3f}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate rules vs ML vs combined")
    parser.add_argument("--labels", default="/data/labels.jsonl")
    parser.add_argument("--model", default="models/isolation_forest.joblib")
    parser.add_argument("--train-days", type=int, default=21)
    parser.add_argument("--output", default="/docs/evaluation.md")
    parser.add_argument("--pr-curve", default="/docs/pr_curve.png")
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
            pr_curve_path=Path(args.pr_curve),
        )
        await asyncio.to_thread(_write_output, Path(args.output), markdown)
        print(f"wrote {args.output}", file=sys.stderr)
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
