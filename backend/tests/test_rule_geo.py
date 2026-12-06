"""GeoRule: haversine, implied speed, and the out-of-order and equal-time edge cases."""

import pytest
from redis.asyncio import Redis

from app.rules import GeoRule
from app.rules.geo import haversine_km
from tests.helpers import T0, make_tx

NEW_YORK = {"lat": 40.7128, "lon": -74.0060}
LOS_ANGELES = {"lat": 34.0522, "lon": -118.2437}
NEWARK = {"lat": 40.7357, "lon": -74.1724}  # about 14 km from New York


def test_haversine_known_distances() -> None:
    assert haversine_km(0, 0, 0, 0) == 0
    assert haversine_km(40.7128, -74.0060, 34.0522, -118.2437) == pytest.approx(3936, abs=15)
    assert haversine_km(0, 0, 0, 1) == pytest.approx(111.2, abs=0.5)


def test_haversine_is_symmetric_and_handles_antipodes_and_the_date_line() -> None:
    forward = haversine_km(10, 20, -30, 140)
    assert forward == pytest.approx(haversine_km(-30, 140, 10, 20))
    assert haversine_km(0, 0, 0, 180) == pytest.approx(20015, abs=5)
    assert haversine_km(0, 179.5, 0, -179.5) == pytest.approx(111.2, abs=0.5)
    assert haversine_km(90, 0, -90, 0) == pytest.approx(20015, abs=5)


async def test_first_transaction_is_never_triggered(redis: Redis) -> None:
    result = await GeoRule(redis).evaluate(make_tx(0, **NEW_YORK))
    assert not result.triggered
    assert result.score == 0
    assert "first transaction" in result.reason
    assert await redis.hget("vigil:geo:card_1", "ts") is not None


async def test_cross_country_in_ten_minutes_triggers(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    result = await rule.evaluate(make_tx(600, **LOS_ANGELES))
    assert result.triggered
    assert result.name == "geo"
    assert result.score == 1.0
    assert "km/h" in result.reason
    assert "10 min" in result.reason


async def test_cross_country_in_six_hours_is_plausible(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    result = await rule.evaluate(make_tx(6 * 3600, **LOS_ANGELES))
    assert not result.triggered
    assert "plausible" in result.reason


async def test_score_scales_with_speed(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    # About 3936 km in 4 h is roughly 985 km/h: just over the limit.
    slow = await rule.evaluate(make_tx(4 * 3600, **LOS_ANGELES))
    assert slow.triggered
    assert 0.5 < slow.score < 0.6


async def test_short_hop_is_ignored_even_when_it_is_fast(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    # 14 km in one second is a huge implied speed, but under the 100 km floor.
    result = await rule.evaluate(make_tx(1, **NEWARK))
    assert not result.triggered
    assert "within 100 km" in result.reason


async def test_distance_floor_is_exclusive(redis: Redis) -> None:
    distance = haversine_km(NEW_YORK["lat"], NEW_YORK["lon"], NEWARK["lat"], NEWARK["lon"])
    at_floor = GeoRule(redis, min_distance_km=distance)
    await at_floor.evaluate(make_tx(0, **NEW_YORK))
    assert not (await at_floor.evaluate(make_tx(1, **NEWARK))).triggered


async def test_speed_limit_is_exclusive_and_configurable(redis: Redis) -> None:
    distance = haversine_km(
        NEW_YORK["lat"], NEW_YORK["lon"], LOS_ANGELES["lat"], LOS_ANGELES["lon"]
    )
    rule = GeoRule(redis, max_speed_kmh=distance / 2, min_distance_km=100)
    await rule.evaluate(make_tx(0, card_id="c_exact", **NEW_YORK))
    exact = await rule.evaluate(make_tx(7200, card_id="c_exact", **LOS_ANGELES))
    assert not exact.triggered
    await rule.evaluate(make_tx(0, card_id="c_fast", **NEW_YORK))
    faster = await rule.evaluate(make_tx(7199, card_id="c_fast", **LOS_ANGELES))
    assert faster.triggered


async def test_equal_timestamps_far_apart_trigger_without_crashing(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    result = await rule.evaluate(make_tx(0, **LOS_ANGELES))
    assert result.triggered
    assert result.score == 1.0
    assert "no time" in result.reason


async def test_equal_timestamps_same_place_are_fine(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    result = await rule.evaluate(make_tx(0, **NEW_YORK))
    assert not result.triggered


async def test_out_of_order_transaction_is_skipped_and_does_not_overwrite(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(1000, **NEW_YORK))
    older = await rule.evaluate(make_tx(0, **LOS_ANGELES))
    assert not older.triggered
    assert older.score == 0
    assert "older" in older.reason
    stored = await redis.hgetall("vigil:geo:card_1")
    assert float(stored["lat"]) == pytest.approx(NEW_YORK["lat"])
    assert float(stored["ts"]) == pytest.approx(T0.timestamp() + 1000)


async def test_clock_skew_then_normal_traffic_still_works(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(1000, **NEW_YORK))
    await rule.evaluate(make_tx(-5000, **LOS_ANGELES))  # skewed device clock
    result = await rule.evaluate(make_tx(1060, **NEW_YORK))
    assert not result.triggered
    assert "within 100 km" in result.reason


async def test_new_location_replaces_the_old_one_after_the_check(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    await rule.evaluate(make_tx(7200, **LOS_ANGELES))
    stored = await redis.hgetall("vigil:geo:card_1")
    assert float(stored["lat"]) == pytest.approx(LOS_ANGELES["lat"])
    back = await rule.evaluate(make_tx(7260, **NEW_YORK))
    assert back.triggered


async def test_cards_are_tracked_separately(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, card_id="card_a", **NEW_YORK))
    other = await rule.evaluate(make_tx(1, card_id="card_b", **LOS_ANGELES))
    assert not other.triggered
    assert "first transaction" in other.reason


async def test_key_is_namespaced_and_has_a_ttl(redis: Redis) -> None:
    await GeoRule(redis, ttl_seconds=600).evaluate(make_tx(0, card_id="card_ttl", **NEW_YORK))
    assert 0 < await redis.ttl("vigil:geo:card_ttl") <= 600


async def test_ttl_is_refreshed_even_for_skipped_older_transactions(redis: Redis) -> None:
    rule = GeoRule(redis, ttl_seconds=600)
    await rule.evaluate(make_tx(1000, **NEW_YORK))
    await redis.expire("vigil:geo:card_1", 5)
    await rule.evaluate(make_tx(0, **NEW_YORK))
    assert await redis.ttl("vigil:geo:card_1") > 100


async def test_poles_and_date_line_do_not_crash(redis: Redis) -> None:
    rule = GeoRule(redis)
    await rule.evaluate(make_tx(0, lat=90, lon=0))
    pole = await rule.evaluate(make_tx(10, lat=-90, lon=180))
    assert pole.triggered
    await rule.evaluate(make_tx(0, card_id="c2", lat=0, lon=179.9))
    wrap = await rule.evaluate(make_tx(60, card_id="c2", lat=0, lon=-179.9))
    assert not wrap.triggered


@pytest.mark.parametrize(
    "kwargs",
    [{"max_speed_kmh": 0}, {"min_distance_km": -1}, {"ttl_seconds": 0}],
)
def test_rejects_invalid_configuration(redis: Redis, kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        GeoRule(redis, **kwargs)
