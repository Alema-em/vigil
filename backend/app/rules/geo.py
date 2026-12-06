"""Impossible travel: a card used too far from its last use for the time that passed."""

import math

from redis.asyncio import Redis

from app.models import Transaction
from app.rules.base import Rule, RuleResult, scaled_score

_EARTH_RADIUS_KM = 6371.0088

# Read the previous location, then store the new one, as a single atomic step.
# Returns {"first"} when there was no previous location, {"older", lat, lon, ts} when the
# new transaction is older than the stored one (the stored location is kept), and
# {"ok", lat, lon, ts} otherwise (the new location replaces it). Equal timestamps count
# as "ok" so the latest write wins.
_LAST_LOCATION_SCRIPT = """
local prev = redis.call('HMGET', KEYS[1], 'lat', 'lon', 'ts')
local ts = tonumber(ARGV[3])
local function store()
  redis.call('HSET', KEYS[1], 'lat', ARGV[1], 'lon', ARGV[2], 'ts', ARGV[3])
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
end
if prev[3] == false then
  store()
  return {'first'}
end
if ts < tonumber(prev[3]) then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
  return {'older', prev[1], prev[2], prev[3]}
end
store()
return {'ok', prev[1], prev[2], prev[3]}
"""


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


class GeoRule(Rule):
    """Trigger when implied speed is above `max_speed_kmh` and distance above `min_distance_km`.

    State is a hash per card (`vigil:geo:{card_id}`) holding the last location and event
    time. Speed uses event time, never the wall clock.

    Edge cases:
    - First transaction for a card: nothing to compare, not triggered.
    - Older than the stored location (out of order): check skipped, stored location kept.
    - Same timestamp: no time has passed, so any move above `min_distance_km` is
      impossible. Triggered with the maximum score; same place is not triggered.
    """

    name = "geo"

    def __init__(
        self,
        redis: Redis,
        *,
        max_speed_kmh: float = 900.0,
        min_distance_km: float = 100.0,
        ttl_seconds: int = 7 * 24 * 3600,
    ) -> None:
        if max_speed_kmh <= 0:
            raise ValueError("max_speed_kmh must be positive")
        if min_distance_km < 0:
            raise ValueError("min_distance_km must not be negative")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        self._redis = redis
        self._max_speed = max_speed_kmh
        self._min_distance = min_distance_km
        self._ttl = ttl_seconds
        self._script = redis.register_script(_LAST_LOCATION_SCRIPT)

    async def evaluate(self, tx: Transaction) -> RuleResult:
        event_time = tx.timestamp.timestamp()
        reply = await self._script(
            keys=[f"vigil:geo:{tx.card_id}"],
            args=[repr(tx.lat), repr(tx.lon), repr(event_time), self._ttl],
        )
        status = _text(reply[0])

        if status == "first":
            return self._clear("first transaction on this card, no previous location")
        if status == "older":
            return self._clear("transaction is older than the last known location, check skipped")

        prev_lat, prev_lon, prev_time = (float(_text(item)) for item in reply[1:4])
        distance = haversine_km(prev_lat, prev_lon, tx.lat, tx.lon)
        elapsed = event_time - prev_time

        if distance <= self._min_distance:
            return self._clear(f"moved {distance:.1f} km, within {self._min_distance:g} km")

        if elapsed <= 0:
            return RuleResult(
                name=self.name,
                triggered=True,
                score=1.0,
                reason=f"moved {distance:.0f} km with no time between payments",
            )

        speed = distance / (elapsed / 3600)
        if speed <= self._max_speed:
            return self._clear(
                f"moved {distance:.0f} km in {_duration(elapsed)} ({speed:.0f} km/h), plausible"
            )
        return RuleResult(
            name=self.name,
            triggered=True,
            score=scaled_score(speed, self._max_speed),
            reason=(
                f"moved {distance:.0f} km in {_duration(elapsed)}, implied speed "
                f"{speed:.0f} km/h exceeds {self._max_speed:g} km/h"
            ),
        )

    def _clear(self, reason: str) -> RuleResult:
        return RuleResult(name=self.name, triggered=False, score=0.0, reason=reason)


def _text(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _duration(seconds: float) -> str:
    if seconds < 120:
        return f"{seconds:.0f}s"
    if seconds < 7200:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"
