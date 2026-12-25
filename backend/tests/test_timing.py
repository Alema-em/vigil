"""Per-stage ingest timing helpers."""

from app.timing import StageClock, configure, enabled, record, snapshot


def test_timing_disabled_records_nothing() -> None:
    configure(False)
    record("rules", 1.5)
    assert not enabled()
    assert snapshot()["rules"]["count"] == 0.0


def test_timing_p50_and_stage_clock() -> None:
    configure(True)
    record("rules", 1.0)
    record("rules", 3.0)
    record("rules", 2.0)
    snap = snapshot()
    assert snap["rules"]["count"] == 3.0
    assert snap["rules"]["p50_ms"] == 2.0
    clock = StageClock()
    clock.split("db_flush")
    assert snapshot()["db_flush"]["count"] == 1.0
    clock.mark()
    assert snapshot()["rules"]["count"] == 3.0
    configure(False)
