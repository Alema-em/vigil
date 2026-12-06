"""Load simulator labels and print precision / recall / F1 for the rules engine.

Usage:
    python -m scripts.eval_rules --labels data/labels.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select, text

from app.config import get_settings
from app.db import (
    GroundTruthRow,
    RuleResultRow,
    create_tables,
    dispose_engine,
    get_session_factory,
    init_engine,
)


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
    """Precision/recall over `universe` (default: fraud ∪ flagged).

    A transaction is a true positive when it is both fraud and flagged.
    """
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


def _fmt(value: float | None) -> str:
    if value is None:
        return "  n/a"
    return f"{value:6.3f}"


def render_table(
    overall: Metrics,
    per_rule: Sequence[tuple[str, Metrics]],
    per_pattern: Sequence[tuple[str, Metrics]],
) -> str:
    lines = [
        "Vigil rule evaluation",
        "",
        "Overall (flagged = any rule triggered)",
        f"  precision {_fmt(overall.precision)}   recall {_fmt(overall.recall)}"
        f"   F1 {_fmt(overall.f1)}",
        f"  TP={overall.true_positives}  FP={overall.false_positives}"
        f"  FN={overall.false_negatives}  fraud={overall.support}",
        "",
        "Per rule",
        f"  {'rule':<12} {'P':>6} {'R':>6} {'F1':>6} {'TP':>5} {'FP':>5} {'FN':>5}",
    ]
    for name, metrics in per_rule:
        lines.append(
            f"  {name:<12} {_fmt(metrics.precision)} {_fmt(metrics.recall)} "
            f"{_fmt(metrics.f1)} {metrics.true_positives:5d} "
            f"{metrics.false_positives:5d} {metrics.false_negatives:5d}"
        )
    lines.extend(
        [
            "",
            "Per fraud pattern (recall only)",
            f"  {'pattern':<20} {'recall':>6} {'caught':>7} {'total':>7}",
        ]
    )
    for name, metrics in per_pattern:
        caught = metrics.true_positives
        total = metrics.support
        lines.append(f"  {name:<20} {_fmt(metrics.recall)} {caught:7d} {total:7d}")
    return "\n".join(lines)


def load_labels(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        raise FileNotFoundError(f"labels file not found: {path}")
    rows: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON") from exc
            if "tx_id" not in payload or "is_fraud" not in payload:
                raise ValueError(f"{path}:{line_no}: missing tx_id or is_fraud")
            rows.append(payload)
    return rows


async def load_ground_truth(path: Path) -> int:
    rows = load_labels(path)
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(delete(GroundTruthRow))
        for payload in rows:
            pattern = payload.get("pattern")
            session.add(
                GroundTruthRow(
                    tx_id=UUID(str(payload["tx_id"])),
                    is_fraud=bool(payload["is_fraud"]),
                    pattern=str(pattern) if pattern else None,
                )
            )
        await session.commit()
    return len(rows)


async def evaluate() -> tuple[Metrics, list[tuple[str, Metrics]], list[tuple[str, Metrics]]]:
    factory = get_session_factory()
    async with factory() as session:
        truth = (await session.execute(select(GroundTruthRow))).scalars().all()
        results = (await session.execute(select(RuleResultRow))).scalars().all()

    fraud = {row.tx_id for row in truth if row.is_fraud}
    universe = {row.tx_id for row in truth}
    any_flagged = {row.transaction_id for row in results if row.triggered}
    overall = compute_metrics(flagged=any_flagged, fraud=fraud, universe=universe)

    rule_names = sorted({row.name for row in results})
    per_rule: list[tuple[str, Metrics]] = []
    for name in rule_names:
        flagged = {row.transaction_id for row in results if row.name == name and row.triggered}
        per_rule.append((name, compute_metrics(flagged=flagged, fraud=fraud, universe=universe)))

    patterns = sorted({row.pattern for row in truth if row.is_fraud and row.pattern})
    per_pattern: list[tuple[str, Metrics]] = []
    for pattern in patterns:
        pattern_fraud = {row.tx_id for row in truth if row.pattern == pattern}
        # A pattern transaction is "caught" if any rule triggered on it.
        per_pattern.append(
            (
                pattern,
                compute_metrics(flagged=any_flagged, fraud=pattern_fraud, universe=pattern_fraud),
            )
        )
    return overall, per_rule, per_pattern


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate Vigil rules against ground truth")
    parser.add_argument(
        "--labels",
        default="data/labels.jsonl",
        help="JSONL labels written by the simulator",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="override DATABASE_URL (defaults to settings / env)",
    )
    return parser.parse_args(argv)


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    url = args.database_url or settings.database_url
    init_engine(url)
    try:
        await create_tables()
        loaded = await load_ground_truth(Path(args.labels))
        overall, per_rule, per_pattern = await evaluate()
        # Make sure Postgres sees the new table even if the API started earlier.
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
        print(render_table(overall, per_rule, per_pattern))
        print(f"\nloaded {loaded} labels from {args.labels}", file=sys.stderr)
        return 0
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return asyncio.run(_async_main(args))
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"eval failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
