"""Pydantic models for the transaction ingest API."""

import math
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID_MAX = 64


class HealthResponse(BaseModel):
    status: Literal["ok"]
    model_ready: bool


class Transaction(BaseModel):
    """A card payment. Amount is positive cents-precision decimal. Timestamp is UTC."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    card_id: str = Field(min_length=1, max_length=_ID_MAX)
    account_id: str = Field(min_length=1, max_length=_ID_MAX)
    merchant_id: str = Field(min_length=1, max_length=_ID_MAX)
    merchant_category: str = Field(min_length=1, max_length=_ID_MAX)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    device_id: str = Field(min_length=1, max_length=_ID_MAX)
    timestamp: datetime

    @field_validator("amount", mode="before")
    @classmethod
    def coerce_amount(cls, value: object) -> object:
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("amount must be finite")
            return Decimal(str(round(value, 2)))
        return value

    @field_validator("amount")
    @classmethod
    def quantize_amount(cls, value: Decimal) -> Decimal:
        quantized = value.quantize(Decimal("0.01"))
        if quantized != value:
            raise ValueError("amount must have at most 2 decimal places")
        return quantized

    @field_validator(
        "card_id",
        "account_id",
        "merchant_id",
        "merchant_category",
        "device_id",
    )
    @classmethod
    def strip_identifier(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("lat", "lon")
    @classmethod
    def finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("coordinate must be finite")
        return value

    @field_validator("timestamp")
    @classmethod
    def aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("timestamp must be timezone-aware")
        return value.astimezone(UTC)
