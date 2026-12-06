"""Amount outlier: a payment far above an account's usual spend."""

import math

from redis.asyncio import Redis

from app.models import Transaction
from app.rules.base import Rule, RuleResult, scaled_score

# Welford's online algorithm, run inside Redis so two concurrent payments on one account
# cannot interleave their read and write of count, mean and M2. It returns the state as it
# was BEFORE this amount, so the caller judges the amount against a baseline that excludes
# it, while the amount is still folded in for next time. Floats are stored with %.17g to
# keep full double precision.
_WELFORD_SCRIPT = """
local s = redis.call('HMGET', KEYS[1], 'n', 'mean', 'm2')
local n = tonumber(s[1]) or 0
local mean = tonumber(s[2]) or 0
local m2 = tonumber(s[3]) or 0
local x = tonumber(ARGV[1])
local n2 = n + 1
local delta = x - mean
local mean2 = mean + delta / n2
local m2_2 = m2 + delta * (x - mean2)
redis.call('HSET', KEYS[1],
  'n', string.format('%d', n2),
  'mean', string.format('%.17g', mean2),
  'm2', string.format('%.17g', m2_2))
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
return {string.format('%d', n), string.format('%.17g', mean), string.format('%.17g', m2)}
"""


class AmountRule(Rule):
    """Trigger when amount is above mean + `sigma` * std of the account's earlier payments.

    State is a hash per account (`vigil:amt:{account_id}`) with count, mean and M2.
    Needs at least `min_history` earlier payments, otherwise it never triggers.
    Std is the sample standard deviation (n - 1), floored at `std_floor_ratio` * mean (and at
    one cent) so a zero-variance account does not trigger on a tiny difference. Outliers are
    folded into the baseline after they are judged, like every other payment.
    """

    name = "amount"

    def __init__(
        self,
        redis: Redis,
        *,
        min_history: int = 10,
        sigma: float = 3.0,
        std_floor_ratio: float = 0.10,
        ttl_seconds: int = 7 * 24 * 3600,
    ) -> None:
        if min_history < 1:
            raise ValueError("min_history must be at least 1")
        if sigma <= 0:
            raise ValueError("sigma must be positive")
        if std_floor_ratio < 0:
            raise ValueError("std_floor_ratio must not be negative")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        self._min_history = min_history
        self._sigma = sigma
        self._floor_ratio = std_floor_ratio
        self._ttl = ttl_seconds
        self._script = redis.register_script(_WELFORD_SCRIPT)

    async def evaluate(self, tx: Transaction) -> RuleResult:
        amount = float(tx.amount)
        reply = await self._script(
            keys=[f"vigil:amt:{tx.account_id}"],
            args=[repr(amount), self._ttl],
        )
        count = int(_text(reply[0]))
        mean = float(_text(reply[1]))
        m2 = float(_text(reply[2]))

        if count < self._min_history:
            return RuleResult(
                name=self.name,
                triggered=False,
                score=0.0,
                reason=(
                    f"only {count} earlier payment(s) on this account, "
                    f"need {self._min_history} for a baseline"
                ),
            )

        variance = m2 / (count - 1) if count > 1 else 0.0
        std = math.sqrt(max(variance, 0.0))
        effective_std = max(std, self._floor_ratio * mean, 0.01)
        z = (amount - mean) / effective_std

        if z <= self._sigma:
            return RuleResult(
                name=self.name,
                triggered=False,
                score=0.0,
                reason=f"amount {amount:.2f} is {z:.1f} std from the account mean {mean:.2f}",
            )
        return RuleResult(
            name=self.name,
            triggered=True,
            score=scaled_score(z, self._sigma),
            reason=(
                f"amount {amount:.2f} is {z:.1f} std above the account mean {mean:.2f} "
                f"(limit {self._sigma:g}, {count} earlier payments)"
            ),
        )


def _text(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)
