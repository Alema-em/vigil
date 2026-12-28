"""Async SQLAlchemy engine and the transactions table."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TextClause,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

engine: AsyncEngine | None = None
session_factory: async_sessionmaker[AsyncSession] | None = None


class Base(DeclarativeBase):
    pass


class TZDateTime(TypeDecorator[datetime]):
    """Store timezone-aware datetimes and always return UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("timestamp must be timezone-aware")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class TransactionRow(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transactions_amount_positive"),
        CheckConstraint("lat >= -90 AND lat <= 90", name="ck_transactions_lat"),
        CheckConstraint("lon >= -180 AND lon <= 180", name="ck_transactions_lon"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    card_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    merchant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    merchant_category: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    lat: Mapped[float] = mapped_column(nullable=False)
    lon: Mapped[float] = mapped_column(nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(TZDateTime(), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(
        TZDateTime(), nullable=False, server_default=func.now(), index=True
    )
    risk_score: Mapped[int | None] = mapped_column(nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    anomaly_score: Mapped[float | None] = mapped_column(Float, nullable=True)


class RuleResultRow(Base):
    """One row per rule per transaction. A transaction with no rows had no rules run."""

    __tablename__ = "rule_results"
    __table_args__ = (CheckConstraint("score >= 0 AND score <= 1", name="ck_rule_results_score"),)

    transaction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("transactions.id"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    triggered: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class GroundTruthRow(Base):
    """Simulator labels. pattern is null for normal traffic."""

    __tablename__ = "ground_truth"

    tx_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    is_fraud: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    pattern: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    episode_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ring_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class AlertRow(Base):
    """One alert per medium or high transaction. Paginate by id, not event time."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("level IN ('medium', 'high')", name="ck_alerts_level"),
        CheckConstraint(
            "status IN ('open', 'true_positive', 'false_positive')",
            name="ck_alerts_status",
        ),
        Index("ix_alerts_status_id", "status", "id"),
        Index("ix_alerts_level_id", "level", "id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    transaction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("transactions.id"), unique=True, nullable=False
    )
    risk: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    reasons: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime(), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)


def init_engine(url: str, *, pool_size: int = 20, max_overflow: int = 20) -> None:
    """Create the global async engine. SQLite uses one shared connection for tests."""
    global engine, session_factory
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["poolclass"] = StaticPool
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = pool_size
        kwargs["max_overflow"] = max_overflow
    engine = create_async_engine(url, **kwargs)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def dispose_engine() -> None:
    global engine, session_factory
    if engine is not None:
        await engine.dispose()
    engine = None
    session_factory = None


def get_engine() -> AsyncEngine:
    if engine is None:
        raise RuntimeError("database is not initialized")
    return engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if session_factory is None:
        raise RuntimeError("database is not initialized")
    return session_factory


async def create_tables() -> None:
    async with get_engine().begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # create_all skips tables that already exist, so a database created before this index
        # existed would never get it. There is no Alembic yet, so add it explicitly.
        await connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_transactions_card_id ON transactions (card_id)")
        )
        # create_all will not add columns to tables that already exist (Phase 1/2/3 DBs).
        from contextlib import suppress

        for statement in (
            "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS risk_score INTEGER",
            "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS risk_level VARCHAR(16)",
            "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS anomaly_score FLOAT",
            "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS "
            "ingested_at TIMESTAMPTZ DEFAULT NOW()",
            "ALTER TABLE ground_truth ADD COLUMN IF NOT EXISTS episode_id VARCHAR(64)",
            "ALTER TABLE ground_truth ADD COLUMN IF NOT EXISTS ring_id VARCHAR(64)",
            "CREATE INDEX IF NOT EXISTS ix_transactions_ingested_at ON transactions (ingested_at)",
        ):
            # SQLite in-memory tests already have the full schema from create_all.
            with suppress(Exception):
                await connection.execute(text(statement))


async def ping() -> None:
    statement: TextClause = text("SELECT 1")
    async with get_session_factory()() as session:
        await session.execute(statement)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session
