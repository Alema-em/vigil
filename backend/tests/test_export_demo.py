"""Helpers used to trim and time the static demo replay."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest

from app.db import AlertRow, TransactionRow
from scripts.export_demo import (
    exported_alert_index,
    flagged_share_by_window,
    isoformat,
    ledger_for_export,
    linked_payload,
    offset_ms,
    round_float,
    split_warmup,
    throughput_series,
)
from tests.helpers import T0


def test_throughput_series_buckets_by_rate() -> None:
    assert throughput_series(0, 20) == [0]
    series = throughput_series(45, 20)
    assert series[0] == 20
    assert series[1] == 20
    assert series[2] == 5
    assert sum(series) == 45


def test_offset_ms_follows_ingest_order() -> None:
    assert offset_ms(0, 20) == 0
    assert offset_ms(20, 20) == 1000
    assert offset_ms(1, 20) == 50


def test_isoformat_uses_zulu() -> None:
    stamp = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert isoformat(stamp) == "2026-01-01T12:00:00Z"


def test_round_float_trims_replay_numbers() -> None:
    assert round_float(40.71281234, 4) == 40.7128
    assert round_float(1.23456, 3) == 1.235


def test_linked_payload_is_null_for_an_isolated_account() -> None:
    payload = linked_payload(
        account_id="acc_a",
        timestamp=T0,
        payments=[("acc_a", "dev_1", T0)],
        alerts=[("acc_a", T0, 1)],
        window_seconds=3600,
    )
    assert payload is None


def _alert_row(alert_id: int, tx_id: UUID) -> AlertRow:
    return AlertRow(
        id=alert_id,
        transaction_id=tx_id,
        risk=55,
        level="medium",
        reasons=["device used by 4 accounts in 24h (limit 3)"],
        status="open",
    )


def test_exported_alert_index_drops_warmup_alerts() -> None:
    warmup = _tx_row(T0, "00000000-0000-4000-8000-000000000001")
    exported = _tx_row(T0 + timedelta(days=6), "00000000-0000-4000-8000-000000000002")
    rows = [(_alert_row(1, warmup.id), warmup), (_alert_row(2, exported.id), exported)]
    index = exported_alert_index(rows, {exported.id})
    assert index == [(exported.account_id, exported.timestamp, 2)]


def test_linked_payload_counts_only_exported_alerts() -> None:
    later = T0 + timedelta(minutes=5)
    warmup_alert = ("acc_a", T0, 1)
    exported_alerts = [("acc_b", later, 2)]
    payload = linked_payload(
        account_id="acc_a",
        timestamp=later,
        payments=[("acc_a", "dev_ring", T0), ("acc_b", "dev_ring", later)],
        alerts=exported_alerts,
        window_seconds=3600,
    )
    assert payload is not None
    assert payload["open_alert_count"] == 1
    latest = {row["account_id"]: row["latest_alert_id"] for row in payload["accounts"]}
    assert latest["acc_a"] is None
    assert latest["acc_b"] == 2
    with_warmup = linked_payload(
        account_id="acc_a",
        timestamp=later,
        payments=[("acc_a", "dev_ring", T0), ("acc_b", "dev_ring", later)],
        alerts=[warmup_alert, *exported_alerts],
        window_seconds=3600,
    )
    assert with_warmup is not None
    assert with_warmup["open_alert_count"] == 2


def test_linked_payload_lists_shared_accounts() -> None:
    later = T0 + timedelta(minutes=5)
    payload = linked_payload(
        account_id="acc_a",
        timestamp=later,
        payments=[("acc_a", "dev_ring", T0), ("acc_b", "dev_ring", later)],
        alerts=[("acc_a", T0, 1), ("acc_b", later, 2)],
        window_seconds=3600,
    )
    assert payload is not None
    assert {row["account_id"] for row in payload["accounts"]} == {"acc_a", "acc_b"}
    assert payload["shared_device_ids"] == ["dev_ring"]
    assert payload["open_alert_count"] == 2
    assert payload["accounts"][0]["latest_alert_id"] in {1, 2}


def _tx_row(stamp: datetime, tx_id: str) -> TransactionRow:
    return TransactionRow(
        id=UUID(tx_id),
        card_id="card_1",
        account_id="acc_1",
        merchant_id="shop",
        merchant_category="grocery",
        amount=Decimal("10.00"),
        currency="USD",
        lat=40.0,
        lon=-74.0,
        device_id="dev_1",
        timestamp=stamp,
    )


def test_split_warmup_keeps_later_payments_for_export() -> None:
    rows = [
        _tx_row(T0, "00000000-0000-4000-8000-000000000001"),
        _tx_row(T0 + timedelta(days=2), "00000000-0000-4000-8000-000000000002"),
        _tx_row(T0 + timedelta(days=5), "00000000-0000-4000-8000-000000000003"),
        _tx_row(T0 + timedelta(days=6), "00000000-0000-4000-8000-000000000004"),
    ]
    warmup, exported = split_warmup(rows, 5)
    assert [str(row.id)[-1] for row in warmup] == ["1", "2"]
    assert [str(row.id)[-1] for row in exported] == ["3", "4"]


def test_split_warmup_zero_days_exports_every_payment() -> None:
    rows = [_tx_row(T0, "00000000-0000-4000-8000-000000000001")]
    warmup, exported = split_warmup(rows, 0)
    assert warmup == []
    assert exported == rows


def test_split_warmup_rejects_negative_days() -> None:
    with pytest.raises(ValueError, match="warmup_days"):
        split_warmup([], -1)


def test_ledger_for_export_keeps_recent_warmup_history() -> None:
    rows = [
        _tx_row(T0 + timedelta(hours=index), f"00000000-0000-4000-8000-{index:012d}")
        for index in range(1, 25)
    ]
    exported_ids = {rows[22].id, rows[23].id}
    ledger = ledger_for_export(rows, exported_ids)
    kept_ids = [row[0] for row in ledger]
    assert str(rows[0].id) not in kept_ids
    assert str(rows[1].id) not in kept_ids
    assert str(rows[2].id) in kept_ids
    assert str(rows[22].id) in kept_ids
    assert str(rows[23].id) in kept_ids
    assert len(kept_ids) == 22


def test_flagged_share_by_window_counts_alerts_against_throughput() -> None:
    alerts = [{"offset_ms": 0}, {"offset_ms": 500}, {"offset_ms": 12_000}]
    throughput = [2] * 20
    windows = flagged_share_by_window(alerts, throughput, window_seconds=10)
    assert windows[0] == (0, 20, 2, 0.1)
    assert windows[1] == (10, 20, 1, 0.05)


def test_flagged_share_by_window_rejects_empty_window() -> None:
    with pytest.raises(ValueError, match="window_seconds"):
        flagged_share_by_window([], [10], window_seconds=0)


def test_committed_replay_flag_share_is_realistic() -> None:
    path = Path(__file__).resolve().parents[2] / "frontend" / "public" / "demo" / "replay.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    windows = flagged_share_by_window(payload["alerts"], payload["throughput"])
    assert windows
    first = windows[0]
    assert first[1] > 0
    assert first[3] <= 0.25
    first15_tx = sum(payload["throughput"][:15])
    first15_alerts = sum(1 for alert in payload["alerts"] if int(alert["offset_ms"]) < 15_000)
    assert first15_tx > 0
    assert first15_alerts / first15_tx <= 0.25
    assert all(share <= 0.40 for _start, tx, _flagged, share in windows if tx >= 100)
    total_tx = sum(payload["throughput"])
    assert total_tx > 0
    assert len(payload["alerts"]) / total_tx <= 0.20
