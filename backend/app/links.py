"""Linked accounts from shared-device Redis sets.

Connected components are rebuilt on each request with union-find. Nothing is
cached, so a resolve or a new payment cannot leave a stale graph.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from redis.asyncio import Redis

from app.rules.shared_device import account_devices_key, device_set_key


class UnionFind:
    """Disjoint-set forest with path compression and union by rank."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}
        self._rank: dict[str, int] = {}

    def add(self, item: str) -> None:
        if item not in self._parent:
            self._parent[item] = item
            self._rank[item] = 0

    def find(self, item: str) -> str:
        self.add(item)
        parent = self._parent[item]
        if parent != item:
            self._parent[item] = self.find(parent)
        return self._parent[item]

    def union(self, left: str, right: str) -> None:
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left == root_right:
            return
        if self._rank[root_left] < self._rank[root_right]:
            self._parent[root_left] = root_right
        elif self._rank[root_left] > self._rank[root_right]:
            self._parent[root_right] = root_left
        else:
            self._parent[root_right] = root_left
            self._rank[root_left] += 1

    def component(self, item: str) -> list[str]:
        root = self.find(item)
        return sorted(member for member in self._parent if self.find(member) == root)

    def members(self) -> list[str]:
        return sorted(self._parent)


def _split_member(member: str) -> tuple[str, str] | None:
    sep = member.find("|")
    if sep <= 0 or sep == len(member) - 1:
        return None
    return member[:sep], member[sep + 1 :]


async def _members_in_window(redis: Redis, key: str, window_start: float, at: float) -> list[str]:
    raw = await redis.zrangebyscore(key, f"({window_start!r}", at)
    members: list[str] = []
    for item in raw:
        members.append(item.decode() if isinstance(item, bytes) else str(item))
    return members


async def linked_component(
    redis: Redis,
    account_id: str,
    *,
    at: datetime,
    window_seconds: int,
) -> tuple[list[str], list[str]]:
    """Return (account_ids, shared_device_ids) for the component that contains `account_id`.

    A device is shared when two or more accounts used it inside the window ending at `at`.
    """
    event_time = at.timestamp()
    window_start = event_time - window_seconds
    forest = UnionFind()
    forest.add(account_id)
    devices_for: dict[str, set[str]] = defaultdict(set)
    accounts_for: dict[str, set[str]] = defaultdict(set)
    pending_accounts = [account_id]
    seen_accounts: set[str] = set()
    seen_devices: set[str] = set()

    while pending_accounts:
        current = pending_accounts.pop()
        if current in seen_accounts:
            continue
        seen_accounts.add(current)
        forest.add(current)
        for member in await _members_in_window(
            redis, account_devices_key(current), window_start, event_time
        ):
            parsed = _split_member(member)
            if parsed is None:
                continue
            device_id, _tx_id = parsed
            devices_for[current].add(device_id)
            if device_id in seen_devices:
                continue
            seen_devices.add(device_id)
            for device_member in await _members_in_window(
                redis, device_set_key(device_id), window_start, event_time
            ):
                parsed_device = _split_member(device_member)
                if parsed_device is None:
                    continue
                other_account, _other_tx = parsed_device
                accounts_for[device_id].add(other_account)
                forest.union(current, other_account)
                if other_account not in seen_accounts:
                    pending_accounts.append(other_account)

    accounts = forest.component(account_id)
    shared = sorted(device_id for device_id, users in accounts_for.items() if len(users) >= 2)
    return accounts, shared


def components_from_payments(
    payments: list[tuple[str, str, datetime]],
    *,
    at: datetime,
    window_seconds: int,
) -> dict[str, tuple[list[str], list[str]]]:
    """Build every component from (account_id, device_id, timestamp) rows.

    Used by the demo export so linking does not depend on Redis still holding state.
    """
    window_start = at.timestamp() - window_seconds
    end = at.timestamp()
    forest = UnionFind()
    accounts_for: dict[str, set[str]] = defaultdict(set)
    for account_id, device_id, stamp in payments:
        ts = stamp.timestamp()
        if ts <= window_start or ts > end:
            continue
        forest.add(account_id)
        accounts_for[device_id].add(account_id)
    for users in accounts_for.values():
        ordered = sorted(users)
        for other in ordered[1:]:
            forest.union(ordered[0], other)
    out: dict[str, tuple[list[str], list[str]]] = {}
    for account_id in forest.members():
        accounts = forest.component(account_id)
        shared = sorted(
            device_id
            for device_id, users in accounts_for.items()
            if len(users) >= 2 and users.intersection(accounts)
        )
        out[account_id] = (accounts, shared)
    return out
