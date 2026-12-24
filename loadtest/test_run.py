"""Unit tests for load-test helpers."""

from loadtest.run import keeps_up, percentile


def test_percentile_nearest_rank() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile(values, 50) == 30.0
    assert percentile(values, 100) == 50.0
    assert percentile([], 95) == 0.0


def test_keeps_up_requires_throughput_and_low_errors() -> None:
    assert keeps_up(100, 95, 0.0)
    assert not keeps_up(100, 80, 0.0)
    assert not keeps_up(100, 99, 0.05)
