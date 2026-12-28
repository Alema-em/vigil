"""Helpers used to trim and time the static demo replay."""

from datetime import UTC, datetime, timedelta

from scripts.export_demo import isoformat, linked_payload, offset_ms, round_float, throughput_series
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
