"""Export scored simulator alerts to the static replay file.

Reads stored alerts from a seeded run (after rules and ML scoring) and writes
frontend/public/demo/replay.json. The first warmup days build account history
and are left out of playback. Account history is stored once in a ledger so
the file stays under 1.5 MB.

Usage:
    python -m scripts.export_demo --rate 20 --output ../frontend/public/demo/replay.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.alerts import _amount_str, item_from_rows
from app.config import get_settings
from app.db import (
    AlertRow,
    TransactionRow,
    dispose_engine,
    get_session_factory,
    init_engine,
)
from app.links import components_from_payments

MIN_ALERTS = 250
MAX_ALERTS = 1200
MAX_BYTES = 1_500_000
WARMUP_DAYS = 5
MAX_OPENING_FLAG_SHARE = 0.25
OPENING_SECONDS = 15
MAX_WINDOW_FLAG_SHARE = 0.40
MIN_WINDOW_TX_FOR_SHARE = 100
LEDGER_WARMUP_PER_ACCOUNT = 20


def round_float(value: float, digits: int) -> float:
    return float(f"{value:.{digits}f}")


def isoformat(value: datetime) -> str:
    stamp = value.isoformat()
    if stamp.endswith("+00:00"):
        return stamp[:-6] + "Z"
    return stamp


def throughput_series(tx_count: int, rate: float) -> list[int]:
    """Bucket ingest-order transactions into one-second playback slots."""
    if tx_count <= 0:
        return [0]
    if rate <= 0:
        raise ValueError("rate must be positive")
    last_second = int((tx_count - 1) / rate)
    series = [0] * (last_second + 1)
    for index in range(tx_count):
        series[int(index / rate)] += 1
    return series


def offset_ms(index: int, rate: float) -> int:
    if rate <= 0:
        raise ValueError("rate must be positive")
    return int(round(index * 1000.0 / rate))


def split_warmup(
    tx_rows: list[TransactionRow], warmup_days: int
) -> tuple[list[TransactionRow], list[TransactionRow]]:
    """Keep ingest order. Warmup rows build history and are not replayed."""
    if warmup_days < 0:
        raise ValueError("warmup_days must not be negative")
    if not tx_rows or warmup_days == 0:
        return [], list(tx_rows)
    start = min(row.timestamp for row in tx_rows)
    cutoff = start + timedelta(days=warmup_days)
    warmup = [row for row in tx_rows if row.timestamp < cutoff]
    exported = [row for row in tx_rows if row.timestamp >= cutoff]
    return warmup, exported


def exported_alert_index(
    alert_rows: list[tuple[AlertRow, TransactionRow]], exported_ids: set[UUID]
) -> list[tuple[str, datetime, int]]:
    """Alerts left out of the replay must not affect linked-account counts."""
    return [
        (tx.account_id, tx.timestamp, alert.id) for alert, tx in alert_rows if tx.id in exported_ids
    ]


def flagged_share_by_window(
    alerts: list[dict[str, Any]], throughput: list[int], window_seconds: int = 10
) -> list[tuple[int, int, int, float]]:
    """Return (start_s, tx, alerts, share) for each playback window."""
    if window_seconds < 1:
        raise ValueError("window_seconds must be at least 1")
    windows: list[tuple[int, int, int, float]] = []
    for start in range(0, len(throughput), window_seconds):
        tx = sum(throughput[start : start + window_seconds])
        flagged = sum(
            1
            for alert in alerts
            if start * 1000 <= int(alert["offset_ms"]) < (start + window_seconds) * 1000
        )
        share = flagged / tx if tx else 0.0
        windows.append((start, tx, flagged, share))
    return windows


def ledger_for_export(
    tx_rows: list[TransactionRow], exported_ids: set[UUID]
) -> list[list[str | None]]:
    """Keep every exported payment and the last warmup payments for case-file history."""
    by_account: dict[str, list[TransactionRow]] = {}
    ordered = sorted(tx_rows, key=lambda row: (row.account_id, row.timestamp, str(row.id)))
    for row in ordered:
        by_account.setdefault(row.account_id, []).append(row)
    kept: list[TransactionRow] = []
    for rows in by_account.values():
        warmup = [row for row in rows if row.id not in exported_ids]
        exported = [row for row in rows if row.id in exported_ids]
        kept.extend(warmup[-LEDGER_WARMUP_PER_ACCOUNT:])
        kept.extend(exported)
    kept.sort(key=lambda row: (row.account_id, row.timestamp, str(row.id)))
    return [ledger_row(tx) for tx in kept]


def ledger_row(tx: TransactionRow) -> list[str | None]:
    return [
        str(tx.id),
        tx.account_id,
        _amount_str(tx.amount),
        isoformat(tx.timestamp),
        tx.risk_level,
        tx.merchant_id,
    ]


def compact_alert(
    alert: AlertRow, tx: TransactionRow, ingest_index: int, rate: float
) -> dict[str, Any]:
    item = item_from_rows(alert, tx)
    return {
        "offset_ms": offset_ms(ingest_index, rate),
        "id": item.id,
        "level": item.level,
        "risk": item.risk,
        "reasons": list(item.reasons),
        "amount": item.amount,
        "currency": item.currency,
        "merchant_id": item.merchant_id,
        "merchant_category": item.merchant_category,
        "account_id": item.account_id,
        "card_id": item.card_id,
        "timestamp": isoformat(item.timestamp),
        "transaction_id": str(tx.id),
        "device_id": tx.device_id,
        "lat": round_float(tx.lat, 4),
        "lon": round_float(tx.lon, 4),
        "linked_accounts": None,
    }


def linked_payload(
    *,
    account_id: str,
    timestamp: datetime,
    payments: list[tuple[str, str, datetime]],
    alerts: list[tuple[str, datetime, int]],
    window_seconds: int,
) -> dict[str, Any] | None:
    components = components_from_payments(payments, at=timestamp, window_seconds=window_seconds)
    found = components.get(account_id)
    if found is None:
        return None
    accounts, shared = found
    if len(accounts) < 2:
        return None
    latest: dict[str, tuple[datetime, int]] = {}
    open_count = 0
    account_set = set(accounts)
    for other_account, stamp, alert_id in alerts:
        if other_account not in account_set or stamp > timestamp:
            continue
        open_count += 1
        previous = latest.get(other_account)
        key = (stamp, alert_id)
        if previous is None or key > previous:
            latest[other_account] = key
    return {
        "accounts": [
            {
                "account_id": member,
                "latest_alert_id": latest[member][1] if member in latest else None,
            }
            for member in accounts
        ],
        "shared_device_ids": shared,
        "open_alert_count": open_count,
    }


async def build_replay(*, seed: int, rate: float, warmup_days: int = WARMUP_DAYS) -> dict[str, Any]:
    factory = get_session_factory()
    async with factory() as session:
        tx_rows = (
            (
                await session.execute(
                    select(TransactionRow).order_by(TransactionRow.ingested_at, TransactionRow.id)
                )
            )
            .scalars()
            .all()
        )
        _warmup, exported = split_warmup(list(tx_rows), warmup_days)
        if not exported:
            raise RuntimeError("warmup consumed every transaction; export window is empty")
        exported_ids = {row.id for row in exported}
        index_by_id: dict[UUID, int] = {row.id: index for index, row in enumerate(exported)}

        alert_rows = (
            await session.execute(
                select(AlertRow, TransactionRow)
                .join(TransactionRow, TransactionRow.id == AlertRow.transaction_id)
                .order_by(TransactionRow.timestamp, AlertRow.id)
            )
        ).all()

        payments = [(row.account_id, row.device_id, row.timestamp) for row in tx_rows]
        alert_index = exported_alert_index(list(alert_rows), exported_ids)
        window_seconds = get_settings().shared_device_window_seconds
        alerts = []
        for alert, tx in alert_rows:
            if tx.id not in exported_ids:
                continue
            row = compact_alert(alert, tx, index_by_id[tx.id], rate)
            row["linked_accounts"] = linked_payload(
                account_id=tx.account_id,
                timestamp=tx.timestamp,
                payments=payments,
                alerts=alert_index,
                window_seconds=window_seconds,
            )
            alerts.append(row)
        ledger = ledger_for_export(list(tx_rows), exported_ids)

    alerts.sort(key=lambda row: (row["offset_ms"], row["id"]))
    return {
        "seed": seed,
        "rate": rate,
        "throughput": throughput_series(len(exported), rate),
        "ledger": ledger,
        "alerts": alerts,
    }


def write_replay(payload: dict[str, Any], output: Path) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
    encoded = text.encode("utf-8")
    output.write_bytes(encoded)
    return len(encoded)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export scored alerts for the static demo")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rate", type=float, default=20.0)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("../frontend/public/demo/replay.json"),
    )
    parser.add_argument("--min-alerts", type=int, default=MIN_ALERTS)
    parser.add_argument("--max-alerts", type=int, default=MAX_ALERTS)
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--warmup-days", type=int, default=WARMUP_DAYS)
    parser.add_argument("--max-window-share", type=float, default=MAX_WINDOW_FLAG_SHARE)
    parser.add_argument("--max-opening-share", type=float, default=MAX_OPENING_FLAG_SHARE)
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    if args.rate <= 0:
        print("rate must be positive", file=sys.stderr)
        return 1
    if args.warmup_days < 0:
        print("warmup-days must not be negative", file=sys.stderr)
        return 1
    settings = get_settings()
    init_engine(settings.database_url)
    try:
        payload = await build_replay(seed=args.seed, rate=args.rate, warmup_days=args.warmup_days)
    finally:
        await dispose_engine()

    count = len(payload["alerts"])
    if count < args.min_alerts or count > args.max_alerts:
        print(
            f"alert count {count} is outside {args.min_alerts}-{args.max_alerts}",
            file=sys.stderr,
        )
        return 1

    opening_tx = sum(payload["throughput"][:OPENING_SECONDS])
    opening_alerts = sum(
        1 for alert in payload["alerts"] if int(alert["offset_ms"]) < OPENING_SECONDS * 1000
    )
    opening_share = opening_alerts / opening_tx if opening_tx else 0.0
    if opening_tx > 0 and opening_share > args.max_opening_share:
        print(
            f"flagged share {opening_share:.3f} in the first {OPENING_SECONDS}s "
            f"({opening_alerts}/{opening_tx}) exceeds {args.max_opening_share:.2f}",
            file=sys.stderr,
        )
        return 1

    windows = flagged_share_by_window(payload["alerts"], payload["throughput"])
    hot = [
        row
        for row in windows
        if row[1] >= MIN_WINDOW_TX_FOR_SHARE and row[3] > args.max_window_share
    ]
    if hot:
        start, tx, flagged, share = hot[0]
        print(
            f"flagged share {share:.3f} in {start}-{start + 10}s "
            f"({flagged}/{tx}) exceeds {args.max_window_share:.2f}",
            file=sys.stderr,
        )
        return 1

    size = write_replay(payload, args.output)
    if size > args.max_bytes:
        print(f"replay file is {size} bytes, over {args.max_bytes}", file=sys.stderr)
        return 1
    print(f"wrote {args.output} ({count} alerts, {size} bytes)")
    return 0


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
