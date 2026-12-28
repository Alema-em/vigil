"""Run every rule concurrently for one transaction."""

import asyncio
import logging
from collections.abc import Sequence

from redis.asyncio import Redis

from app.config import Settings
from app.models import Transaction
from app.rules.amount import AmountRule
from app.rules.base import Rule, RuleResult
from app.rules.geo import GeoRule
from app.rules.shared_device import SharedDeviceRule
from app.rules.velocity import VelocityRule

logger = logging.getLogger(__name__)


class RuleEngine:
    """Runs rules with asyncio.gather. One failing rule is logged and left out of the results.

    Rules touch separate Redis keys, so running them together does not make one rule see
    another's state. If Redis is down every rule fails and the result list is empty.
    """

    def __init__(self, rules: Sequence[Rule]) -> None:
        names = [rule.name for rule in rules]
        if len(set(names)) != len(names):
            raise ValueError("rule names must be unique")
        self._rules = tuple(rules)

    @property
    def rules(self) -> tuple[Rule, ...]:
        return self._rules

    async def evaluate(self, tx: Transaction) -> list[RuleResult]:
        outcomes = await asyncio.gather(
            *(rule.evaluate(tx) for rule in self._rules), return_exceptions=True
        )
        results: list[RuleResult] = []
        for rule, outcome in zip(self._rules, outcomes, strict=True):
            if isinstance(outcome, RuleResult):
                results.append(outcome)
            elif isinstance(outcome, Exception):
                logger.error(
                    "rule %s failed for transaction %s",
                    rule.name,
                    tx.id,
                    exc_info=(type(outcome), outcome, outcome.__traceback__),
                )
            else:
                # Cancellation and other BaseExceptions must not be swallowed.
                raise outcome
        return results


def build_rule_engine(redis: Redis, settings: Settings) -> RuleEngine:
    return RuleEngine(
        [
            VelocityRule(
                redis,
                max_payments=settings.velocity_max_payments,
                window_seconds=settings.velocity_window_seconds,
                ttl_seconds=settings.velocity_window_seconds * settings.velocity_ttl_multiplier,
            ),
            GeoRule(
                redis,
                max_speed_kmh=settings.geo_max_speed_kmh,
                min_distance_km=settings.geo_min_distance_km,
                ttl_seconds=settings.state_ttl_seconds,
            ),
            AmountRule(
                redis,
                min_history=settings.amount_min_history,
                sigma=settings.amount_sigma,
                std_floor_ratio=settings.amount_std_floor_ratio,
                ttl_seconds=settings.state_ttl_seconds,
            ),
            SharedDeviceRule(
                redis,
                max_accounts=settings.shared_device_max_accounts,
                window_seconds=settings.shared_device_window_seconds,
                ttl_seconds=settings.shared_device_window_seconds
                * settings.velocity_ttl_multiplier,
            ),
        ]
    )
