"""Shared device: too many distinct accounts on one device inside a window."""

from redis.asyncio import Redis

from app.models import Transaction
from app.rules.base import Rule, RuleResult, scaled_score

# Trim the window, count distinct accounts excluding this payment, then record it.
# The judged count includes the current account, matching the velocity rule: the
# payment is part of the set it is judged against, but a retry cannot double-count
# because the member key includes the transaction id.
_SHARED_DEVICE_SCRIPT = """
local device_key = KEYS[1]
local account_key = KEYS[2]
local event_time = tonumber(ARGV[1])
local window_start = tonumber(ARGV[2])
local device_member = ARGV[3]
local account_member = ARGV[4]
local account_id = ARGV[5]
local ttl = tonumber(ARGV[6])
local tx_id = ARGV[7]

redis.call('ZREMRANGEBYSCORE', device_key, '-inf', window_start)
redis.call('ZREMRANGEBYSCORE', account_key, '-inf', window_start)

local members = redis.call('ZRANGEBYSCORE', device_key, '(' .. ARGV[2], ARGV[1])
local seen = {}
local count = 0
local current_seen = false
for _, member in ipairs(members) do
  local sep = string.find(member, '|', 1, true)
  if sep ~= nil then
    local acc = string.sub(member, 1, sep - 1)
    local tx = string.sub(member, sep + 1)
    if tx ~= tx_id and seen[acc] == nil then
      seen[acc] = true
      count = count + 1
      if acc == account_id then
        current_seen = true
      end
    end
  end
end
local judged = count
if not current_seen then
  judged = count + 1
end

redis.call('ZADD', device_key, event_time, device_member)
redis.call('ZADD', account_key, event_time, account_member)
redis.call('EXPIRE', device_key, ttl)
redis.call('EXPIRE', account_key, ttl)
return judged
"""


def device_set_key(device_id: str) -> str:
    return f"vigil:sd:{device_id}"


def account_devices_key(account_id: str) -> str:
    return f"vigil:acctdev:{account_id}"


class SharedDeviceRule(Rule):
    """Trigger when a device is used by more than `max_accounts` accounts in the window.

    State is a sorted set per device (`vigil:sd:{device_id}`) and a reverse set per
    account (`vigil:acctdev:{account_id}`). Members carry account or device plus the
    transaction id, scores are event time. The window is (t - window, t].
    """

    name = "shared_device"

    def __init__(
        self,
        redis: Redis,
        *,
        max_accounts: int = 3,
        window_seconds: int = 24 * 3600,
        ttl_seconds: int | None = None,
    ) -> None:
        if max_accounts < 1:
            raise ValueError("max_accounts must be at least 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        self._redis = redis
        self._max = max_accounts
        self._window = window_seconds
        self._ttl = ttl_seconds if ttl_seconds is not None else window_seconds * 2
        self._script = redis.register_script(_SHARED_DEVICE_SCRIPT)

    async def evaluate(self, tx: Transaction) -> RuleResult:
        event_time = tx.timestamp.timestamp()
        window_start = event_time - self._window
        tx_id = str(tx.id)
        judged = int(
            await self._script(
                keys=[device_set_key(tx.device_id), account_devices_key(tx.account_id)],
                args=[
                    repr(event_time),
                    repr(window_start),
                    f"{tx.account_id}|{tx_id}",
                    f"{tx.device_id}|{tx_id}",
                    tx.account_id,
                    self._ttl,
                    tx_id,
                ],
            )
        )
        hours = self._window / 3600
        window_label = f"{hours:g}h" if hours >= 1 else f"{self._window}s"
        if judged <= self._max:
            return RuleResult(
                name=self.name,
                triggered=False,
                score=0.0,
                reason=(
                    f"device used by {judged} account(s) in {window_label} (limit {self._max})"
                ),
            )
        return RuleResult(
            name=self.name,
            triggered=True,
            score=scaled_score(judged, self._max),
            reason=f"device used by {judged} accounts in {window_label} (limit {self._max})",
        )
