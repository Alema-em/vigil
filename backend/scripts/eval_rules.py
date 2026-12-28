"""Load simulator labels and print precision / recall / F1 for the rules engine.

Usage:
    python -m scripts.eval_rules --labels data/labels.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from collections.abc import Sequence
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
from scripts.metrics_lib import Metrics, compute_metrics, episode_metrics, fmt


def render_table(
    overall: Metrics,
    per_rule: Sequence[tuple[str, Metrics]],
    per_pattern_tx: Sequence[tuple[str, Metrics]],
    per_pattern_ep: Sequence[tuple[str, Metrics]],
    overall_ep: Metrics,
) -> str:
    lines = [
        "Vigil rule evaluation",
        "",
        "Overall transaction-level (flagged = any rule triggered)",
        f"  precision {fmt(overall.precision)}   recall {fmt(overall.recall)}"
        f"   F1 {fmt(overall.f1)}",
        f"  TP={overall.true_positives}  FP={overall.false_positives}"
        f"  FN={overall.false_negatives}  fraud={overall.support}",
        "",
        f"Overall episode-level recall {fmt(overall_ep.recall)}"
        f"  (caught {overall_ep.true_positives}/{overall_ep.support})",
        "",
        "Per rule",
        f"  {'rule':<12} {'P':>6} {'R':>6} {'F1':>6} {'TP':>5} {'FP':>5} {'FN':>5}",
    ]
    for name, metrics in per_rule:
        lines.append(
            f"  {name:<12} {fmt(metrics.precision)} {fmt(metrics.recall)} "
            f"{fmt(metrics.f1)} {metrics.true_positives:5d} "
            f"{metrics.false_positives:5d} {metrics.false_negatives:5d}"
        )
    lines.extend(
        [
            "",
            "Per fraud pattern",
            f"  {'pattern':<22} {'tx R':>6} {'ep R':>6} {'ep caught':>10} {'episodes':>9}",
        ]
    )
    ep_by_name = dict(per_pattern_ep)
    for name, tx_metrics in per_pattern_tx:
        ep_metrics = ep_by_name.get(name)
        ep_recall = fmt(ep_metrics.recall) if ep_metrics else "  n/a"
        caught = ep_metrics.true_positives if ep_metrics else 0
        total = ep_metrics.support if ep_metrics else 0
        lines.append(f"  {name:<22} {fmt(tx_metrics.recall)} {ep_recall} {caught:10d} {total:9d}")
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
            episode = payload.get("episode_id")
            session.add(
                GroundTruthRow(
                    tx_id=UUID(str(payload["tx_id"])),
                    is_fraud=bool(payload["is_fraud"]),
                    pattern=str(pattern) if pattern else None,
                    episode_id=str(episode) if episode else None,
                    ring_id=str(payload["ring_id"]) if payload.get("ring_id") else None,
                )
            )
        await session.commit()
    return len(rows)


async def evaluate() -> tuple[
    Metrics,
    list[tuple[str, Metrics]],
    list[tuple[str, Metrics]],
    list[tuple[str, Metrics]],
    Metrics,
]:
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

    episode_members: dict[str, set[UUID]] = defaultdict(set)
    episode_pattern: dict[str, str] = {}
    for row in truth:
        if row.episode_id and row.is_fraud:
            episode_members[row.episode_id].add(row.tx_id)
            if row.pattern:
                episode_pattern[row.episode_id] = row.pattern

    overall_ep = episode_metrics(
        flagged_txs=any_flagged,
        episode_members=episode_members,
        fraud_episodes=episode_members.keys(),
    )

    patterns = sorted({row.pattern for row in truth if row.is_fraud and row.pattern})
    per_pattern_tx: list[tuple[str, Metrics]] = []
    per_pattern_ep: list[tuple[str, Metrics]] = []
    for pattern in patterns:
        pattern_fraud = {row.tx_id for row in truth if row.pattern == pattern}
        per_pattern_tx.append(
            (
                pattern,
                compute_metrics(flagged=any_flagged, fraud=pattern_fraud, universe=pattern_fraud),
            )
        )
        pattern_episodes = {episode for episode, name in episode_pattern.items() if name == pattern}
        per_pattern_ep.append(
            (
                pattern,
                episode_metrics(
                    flagged_txs=any_flagged,
                    episode_members=episode_members,
                    fraud_episodes=pattern_episodes,
                ),
            )
        )
    return overall, per_rule, per_pattern_tx, per_pattern_ep, overall_ep


async def ring_recall_line() -> str:
    factory = get_session_factory()
    async with factory() as session:
        truth = (await session.execute(select(GroundTruthRow))).scalars().all()
        results = (await session.execute(select(RuleResultRow))).scalars().all()
    episode_members: dict[str, set[UUID]] = defaultdict(set)
    ring_episodes: set[str] = set()
    for row in truth:
        if row.episode_id and row.is_fraud:
            episode_members[row.episode_id].add(row.tx_id)
            if row.ring_id or row.pattern == "fraud_ring":
                ring_episodes.add(row.episode_id)
    if not ring_episodes:
        return ""
    with_rule = {row.transaction_id for row in results if row.triggered}
    without_rule = {
        row.transaction_id for row in results if row.triggered and row.name != "shared_device"
    }
    caught_with = episode_metrics(
        flagged_txs=with_rule, episode_members=episode_members, fraud_episodes=ring_episodes
    )
    caught_without = episode_metrics(
        flagged_txs=without_rule, episode_members=episode_members, fraud_episodes=ring_episodes
    )
    return (
        f"Ring-episode recall  with shared_device {fmt(caught_with.recall)} "
        f"({caught_with.true_positives}/{caught_with.support})  "
        f"without {fmt(caught_without.recall)} "
        f"({caught_without.true_positives}/{caught_without.support})"
    )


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
        overall, per_rule, per_pattern_tx, per_pattern_ep, overall_ep = await evaluate()
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
        print(render_table(overall, per_rule, per_pattern_tx, per_pattern_ep, overall_ep))
        ring_line = await ring_recall_line()
        if ring_line:
            print()
            print(ring_line)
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
