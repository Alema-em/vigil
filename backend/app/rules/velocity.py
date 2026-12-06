"""Velocity: too many payments on one card inside a sliding window."""

from redis.asyncio import Redis

from app.models import Transaction
from app.rules.base import Rule, RuleResult, scaled_score


class VelocityRule(Rule):
    """Trigger when a card has more than `max_payments` in the `window_seconds` before a payment.

    State is a sorted set per card (`vigil:vel:{card_id}`). Member is the transaction id,
    score is the event time, so replaying the same transaction cannot double count.
    The window is (t - window, t] in event time. Add, trim, count and expire run in one
    MULTI/EXEC, so concurrent payments on a card always see a consistent set.

    The count is a ZCOUNT over the window, not a ZCARD of the whole set, so a late
    (older) transaction is not charged for payments that happened after it.
    """

    name = "velocity"

    def __init__(
        self,
        redis: Redis,
        *,
        max_payments: int = 5,
        window_seconds: int = 120,
        ttl_seconds: int | None = None,
    ) -> None:
        if max_payments < 1:
            raise ValueError("max_payments must be at least 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        self._redis = redis
        self._max = max_payments
        self._window = window_seconds
        self._ttl = ttl_seconds if ttl_seconds is not None else window_seconds * 2

    async def evaluate(self, tx: Transaction) -> RuleResult:
        event_time = tx.timestamp.timestamp()
        window_start = event_time - self._window
        key = f"vigil:vel:{tx.card_id}"

        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {str(tx.id): event_time})
            pipe.zremrangebyscore(key, "-inf", window_start)
            pipe.zcount(key, f"({window_start!r}", event_time)
            pipe.expire(key, self._ttl)
            _, _, count, _ = await pipe.execute()

        count = int(count)
        if count <= self._max:
            return RuleResult(
                name=self.name,
                triggered=False,
                score=0.0,
                reason=f"{count} payment(s) on this card in {self._window}s (limit {self._max})",
            )
        return RuleResult(
            name=self.name,
            triggered=True,
            score=scaled_score(count, self._max),
            reason=(
                f"{count} payments on this card in {self._window}s, "
                f"{count - self._max} over the limit of {self._max}"
            ),
        )
