"""Rule interface and the result every rule returns."""

from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.models import Transaction


class RuleResult(BaseModel):
    """Outcome of one rule for one transaction. Score is 0 to 1."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=64)
    triggered: bool
    score: float = Field(ge=0, le=1)
    reason: str


def scaled_score(value: float, threshold: float) -> float:
    """Map how far `value` is past `threshold` to a score.

    0.5 exactly at the threshold, 1.0 at twice the threshold, capped at 1. Infinity
    scores 1. A triggered rule therefore always scores at least 0.5.
    """
    if threshold <= 0:
        raise ValueError("threshold must be positive")
    return min(1.0, max(0.0, 0.5 * value / threshold))


class Rule(ABC):
    """A fraud rule. Rules own their Redis state and must not share keys."""

    name: ClassVar[str]

    @abstractmethod
    async def evaluate(self, tx: Transaction) -> RuleResult:
        """Judge `tx` against state that excludes it, then record it in that state."""
