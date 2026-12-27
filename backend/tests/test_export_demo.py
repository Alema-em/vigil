"""Helpers used to trim and time the static demo replay."""

from datetime import UTC, datetime

from scripts.export_demo import isoformat, offset_ms, round_float, throughput_series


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
