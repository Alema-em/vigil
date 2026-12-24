"""Per-transaction features shared by training and live scoring.

Both paths build the same FeatureContext from prior activity, then call
`features_from_context`. Live scoring keeps a Redis mirror of that prior state;
batch training walks Postgres history. For identical priors the vectors match.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from redis.asyncio import Redis

from app.models import Transaction
from app.rules.geo import haversine_km

FEATURE_NAMES: tuple[str, ...] = (
    "amount_zscore",
    "seconds_since_last",
    "distance_from_home_km",
    "merchant_category_freq",
    "new_device",
    "card_payments_10m",
)

# Cap so a first payment does not send a literal infinity into the model.
_MAX_SECONDS_SINCE_LAST = 30 * 24 * 3600.0
_TEN_MINUTES = 600.0
_STATE_TTL = 7 * 24 * 3600

# Read prior feature state, then fold the current payment in. Returns the PRIOR
# snapshot so features exclude the current transaction (same contract as the rules).
_FEATURE_UPDATE_SCRIPT = """
local amt_key = KEYS[1]
local meta_key = KEYS[2]
local cat_key = KEYS[3]
local dev_key = KEYS[4]
local vel_key = KEYS[5]
local amount = tonumber(ARGV[1])
local ts = tonumber(ARGV[2])
local lat = ARGV[3]
local lon = ARGV[4]
local category = ARGV[5]
local device = ARGV[6]
local tx_id = ARGV[7]
local ttl = tonumber(ARGV[8])
local window = tonumber(ARGV[9])

local s = redis.call('HMGET', amt_key, 'n', 'mean', 'm2')
local n = tonumber(s[1]) or 0
local mean = tonumber(s[2]) or 0
local m2 = tonumber(s[3]) or 0

local meta = redis.call('HMGET', meta_key, 'last_ts', 'home_lat', 'home_lon')
local last_ts = meta[1]
local home_lat = meta[2]
local home_lon = meta[3]

local cat_count = tonumber(redis.call('HGET', cat_key, category) or '0')
local cat_total = 0
local cats = redis.call('HVALS', cat_key)
for i, v in ipairs(cats) do
  cat_total = cat_total + tonumber(v)
end

local known_device = redis.call('SISMEMBER', dev_key, device)
redis.call('ZREMRANGEBYSCORE', vel_key, '-inf', ts - window)
local vel_count = redis.call('ZCOUNT', vel_key, '(' .. (ts - window), ts)

-- Update amount stats (Welford).
local n2 = n + 1
local delta = amount - mean
local mean2 = mean + delta / n2
local m2_2 = m2 + delta * (amount - mean2)
redis.call('HSET', amt_key, 'n', string.format('%d', n2),
  'mean', string.format('%.17g', mean2), 'm2', string.format('%.17g', m2_2))
redis.call('EXPIRE', amt_key, ttl)

-- Update meta: home is the first payment's location.
if home_lat == false then
  home_lat = lat
  home_lon = lon
end
redis.call('HSET', meta_key, 'last_ts', string.format('%.6f', ts),
  'home_lat', home_lat, 'home_lon', home_lon)
redis.call('EXPIRE', meta_key, ttl)

redis.call('HINCRBY', cat_key, category, 1)
redis.call('EXPIRE', cat_key, ttl)
redis.call('SADD', dev_key, device)
redis.call('EXPIRE', dev_key, ttl)
redis.call('ZADD', vel_key, ts, tx_id)
redis.call('ZREMRANGEBYSCORE', vel_key, '-inf', ts - window)
redis.call('EXPIRE', vel_key, ttl)

local prior_last = last_ts and last_ts or ''
local prior_home_lat = home_lat
local prior_home_lon = home_lon
-- Before the first payment there is no home; report empty so Python treats it as unset.
if n == 0 then
  prior_home_lat = ''
  prior_home_lon = ''
  prior_last = ''
end

return {
  string.format('%d', n),
  string.format('%.17g', mean),
  string.format('%.17g', m2),
  prior_last,
  tostring(prior_home_lat),
  tostring(prior_home_lon),
  string.format('%d', cat_count),
  string.format('%d', cat_total),
  string.format('%d', known_device),
  string.format('%d', vel_count)
}
"""


@dataclass(frozen=True, slots=True)
class FeatureVector:
    """Fixed-order feature vector for the IsolationForest."""

    values: tuple[float, ...]

    def as_list(self) -> list[float]:
        return list(self.values)

    def as_dict(self) -> dict[str, float]:
        return dict(zip(FEATURE_NAMES, self.values, strict=True))


@dataclass
class FeatureContext:
    """Prior account/card state used to score one transaction (excludes that transaction)."""

    amount_count: int = 0
    amount_mean: float = 0.0
    amount_m2: float = 0.0
    last_timestamp: datetime | None = None
    home_lat: float | None = None
    home_lon: float | None = None
    category_counts: dict[str, int] = field(default_factory=dict)
    known_devices: set[str] = field(default_factory=set)
    recent_card_timestamps: list[float] = field(default_factory=list)


def features_from_context(tx: Transaction, ctx: FeatureContext) -> FeatureVector:
    amount = float(tx.amount)
    if ctx.amount_count >= 2:
        variance = ctx.amount_m2 / (ctx.amount_count - 1)
        std = math.sqrt(max(variance, 0.0))
        effective_std = max(std, 0.10 * abs(ctx.amount_mean), 0.01)
        zscore = (amount - ctx.amount_mean) / effective_std
    elif ctx.amount_count == 1 and ctx.amount_mean != 0:
        zscore = (amount - ctx.amount_mean) / max(0.10 * abs(ctx.amount_mean), 0.01)
    else:
        zscore = 0.0

    if ctx.last_timestamp is None:
        seconds_since = _MAX_SECONDS_SINCE_LAST
    else:
        seconds_since = max(0.0, (tx.timestamp - ctx.last_timestamp).total_seconds())
        seconds_since = min(seconds_since, _MAX_SECONDS_SINCE_LAST)

    if ctx.home_lat is None or ctx.home_lon is None:
        distance = 0.0
    else:
        distance = haversine_km(ctx.home_lat, ctx.home_lon, tx.lat, tx.lon)

    total_cats = sum(ctx.category_counts.values())
    if total_cats == 0:
        cat_freq = 0.0
    else:
        cat_freq = ctx.category_counts.get(tx.merchant_category, 0) / total_cats

    new_device = 0.0 if tx.device_id in ctx.known_devices else 1.0

    event_ts = tx.timestamp.timestamp()
    window_start = event_ts - _TEN_MINUTES
    card_10m = sum(1 for stamp in ctx.recent_card_timestamps if window_start < stamp <= event_ts)

    return FeatureVector(
        (
            float(zscore),
            float(seconds_since),
            float(distance),
            float(cat_freq),
            float(new_device),
            float(card_10m),
        )
    )


def features_from_history(
    tx: Transaction,
    account_history: Sequence[Transaction],
    card_history: Sequence[Transaction],
) -> FeatureVector:
    """Batch path: `*_history` are prior payments only (strictly before `tx`)."""
    ctx = context_from_history(account_history, card_history)
    return features_from_context(tx, ctx)


def context_from_history(
    account_history: Sequence[Transaction],
    card_history: Sequence[Transaction],
) -> FeatureContext:
    ctx = FeatureContext()
    if not account_history:
        ctx.recent_card_timestamps = [item.timestamp.timestamp() for item in card_history]
        return ctx

    ordered = sorted(account_history, key=lambda item: item.timestamp)
    first = ordered[0]
    ctx.home_lat = first.lat
    ctx.home_lon = first.lon
    ctx.last_timestamp = ordered[-1].timestamp

    mean = 0.0
    m2 = 0.0
    for index, prior in enumerate(ordered, start=1):
        x = float(prior.amount)
        delta = x - mean
        mean += delta / index
        m2 += delta * (x - mean)
        ctx.category_counts[prior.merchant_category] = (
            ctx.category_counts.get(prior.merchant_category, 0) + 1
        )
        ctx.known_devices.add(prior.device_id)
    ctx.amount_count = len(ordered)
    ctx.amount_mean = mean
    ctx.amount_m2 = m2
    ctx.recent_card_timestamps = [item.timestamp.timestamp() for item in card_history]
    return ctx


_FEATURE_SCRIPTS: dict[int, Any] = {}


def _feature_script(redis: Redis) -> Any:
    """Register the Lua script once per Redis client."""
    key = id(redis)
    script = _FEATURE_SCRIPTS.get(key)
    if script is None:
        script = redis.register_script(_FEATURE_UPDATE_SCRIPT)
        _FEATURE_SCRIPTS[key] = script
    return script


async def features_from_redis(redis: Redis, tx: Transaction) -> FeatureVector:
    """Live path: read-and-update Redis state atomically, score from the prior snapshot."""
    script = _feature_script(redis)
    reply = await script(
        keys=[
            f"vigil:feat:amt:{tx.account_id}",
            f"vigil:feat:meta:{tx.account_id}",
            f"vigil:feat:cat:{tx.account_id}",
            f"vigil:feat:dev:{tx.account_id}",
            f"vigil:feat:vel:{tx.card_id}",
        ],
        args=[
            repr(float(tx.amount)),
            repr(tx.timestamp.timestamp()),
            repr(tx.lat),
            repr(tx.lon),
            tx.merchant_category,
            tx.device_id,
            str(tx.id),
            _STATE_TTL,
            int(_TEN_MINUTES),
        ],
    )
    ctx = _context_from_redis_reply(reply, tx)
    return features_from_context(tx, ctx)


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _context_from_redis_reply(reply: Sequence[Any], tx: Transaction) -> FeatureContext:
    n = int(_text(reply[0]))
    mean = float(_text(reply[1]))
    m2 = float(_text(reply[2]))
    prior_last = _text(reply[3])
    home_lat_s = _text(reply[4])
    home_lon_s = _text(reply[5])
    cat_count = int(_text(reply[6]))
    cat_total = int(_text(reply[7]))
    known_device = int(_text(reply[8]))
    vel_count = int(_text(reply[9]))

    last_timestamp = None
    if prior_last not in ("", "None", "false"):
        last_timestamp = datetime.fromtimestamp(float(prior_last), tz=tx.timestamp.tzinfo)

    home_lat = None
    home_lon = None
    if home_lat_s not in ("", "None", "false") and home_lon_s not in ("", "None", "false"):
        home_lat = float(home_lat_s)
        home_lon = float(home_lon_s)

    # Reconstruct category_counts densely enough for this category's frequency.
    category_counts: dict[str, int] = {}
    if cat_total > 0:
        category_counts[tx.merchant_category] = cat_count
        # Other mass lives under a synthetic key so total matches.
        other = cat_total - cat_count
        if other > 0:
            category_counts["__other__"] = other

    known_devices: set[str] = set()
    if known_device:
        known_devices.add(tx.device_id)
    else:
        # Device is new; leave empty so new_device=1. Other devices do not affect the flag.
        pass

    # Approximate recent card timestamps with `vel_count` identical stamps inside the window.
    # features_from_context only needs the count in (t-600, t], so placeholder stamps work.
    event_ts = tx.timestamp.timestamp()
    recent = [event_ts - 1.0] * vel_count

    return FeatureContext(
        amount_count=n,
        amount_mean=mean,
        amount_m2=m2,
        last_timestamp=last_timestamp,
        home_lat=home_lat,
        home_lon=home_lon,
        category_counts=category_counts,
        known_devices=known_devices,
        recent_card_timestamps=recent,
    )
