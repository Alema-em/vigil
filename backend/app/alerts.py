"""Alert list, detail, resolve and stats endpoints."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import AlertRow, RuleResultRow, TransactionRow, get_session
from app.links import linked_component
from app.ml.model import AnomalyModel
from app.models import Transaction

logger = logging.getLogger(__name__)

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]

AlertLevel = Literal["medium", "high"]
AlertStatus = Literal["open", "true_positive", "false_positive"]
ResolveStatus = Literal["true_positive", "false_positive"]


class AlertItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    level: AlertLevel
    risk: int
    reasons: list[str]
    status: AlertStatus
    created_at: datetime
    amount: str
    currency: str
    merchant_id: str
    merchant_category: str
    account_id: str
    card_id: str
    timestamp: datetime


class AlertListResponse(BaseModel):
    items: list[AlertItem]
    next_cursor: int | None


class RuleResultOut(BaseModel):
    name: str
    triggered: bool
    score: float
    reason: str


class HistoryItem(BaseModel):
    id: UUID
    amount: str
    timestamp: datetime
    risk_score: int | None
    risk_level: str | None
    merchant_id: str


class LinkedAccountOut(BaseModel):
    account_id: str
    latest_alert_id: int | None


class LinkedAccountsOut(BaseModel):
    accounts: list[LinkedAccountOut]
    shared_device_ids: list[str]
    open_alert_count: int


class AlertDetail(BaseModel):
    alert: AlertItem
    transaction: Transaction
    rule_results: list[RuleResultOut]
    anomaly_score: float | None
    account_history: list[HistoryItem]
    linked_accounts: LinkedAccountsOut | None = None


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ResolveStatus


class OpenAlerts(BaseModel):
    high: int
    medium: int


class ResolvedCounts(BaseModel):
    true_positive: int
    false_positive: int


class StatsResponse(BaseModel):
    transactions_per_second: float
    series: list[int] = Field(min_length=60, max_length=60)
    alerts_last_minute: int
    open_alerts: OpenAlerts
    resolved: ResolvedCounts
    precision: float | None
    model_ready: bool
    total_transactions: int


def _amount_str(value: object) -> str:
    return f"{value:.2f}" if not isinstance(value, str) else value


def item_from_rows(alert: AlertRow, tx: TransactionRow) -> AlertItem:
    return AlertItem(
        id=alert.id,
        level=alert.level,
        risk=alert.risk,
        reasons=list(alert.reasons),
        status=alert.status,
        created_at=alert.created_at,
        amount=_amount_str(tx.amount),
        currency=tx.currency,
        merchant_id=tx.merchant_id,
        merchant_category=tx.merchant_category,
        account_id=tx.account_id,
        card_id=tx.card_id,
        timestamp=tx.timestamp,
    )


def _filtered_alerts(
    *,
    cursor: int | None,
    level: AlertLevel | None,
    status: AlertStatus | None,
) -> Select[tuple[AlertRow, TransactionRow]]:
    stmt = (
        select(AlertRow, TransactionRow)
        .join(TransactionRow, TransactionRow.id == AlertRow.transaction_id)
        .order_by(AlertRow.id.desc())
    )
    if cursor is not None:
        stmt = stmt.where(AlertRow.id < cursor)
    if level is not None:
        stmt = stmt.where(AlertRow.level == level)
    if status is not None:
        stmt = stmt.where(AlertRow.status == status)
    return stmt


@router.get("/alerts")
async def list_alerts(
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
    cursor: int | None = Query(default=None, ge=1),
    level: AlertLevel | None = None,
    status: AlertStatus | None = None,
) -> AlertListResponse:
    stmt = _filtered_alerts(cursor=cursor, level=level, status=status).limit(limit + 1)
    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [item_from_rows(alert, tx) for alert, tx in rows]
    next_cursor = items[-1].id if has_more and items else None
    return AlertListResponse(items=items, next_cursor=next_cursor)


async def _load_alert(session: AsyncSession, alert_id: int) -> tuple[AlertRow, TransactionRow]:
    row = (
        await session.execute(
            select(AlertRow, TransactionRow)
            .join(TransactionRow, TransactionRow.id == AlertRow.transaction_id)
            .where(AlertRow.id == alert_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return row[0], row[1]


async def _linked_accounts(
    request: Request,
    session: AsyncSession,
    tx: TransactionRow,
) -> LinkedAccountsOut | None:
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        return None
    settings: Settings = get_settings()
    try:
        account_ids, shared_devices = await linked_component(
            redis,
            tx.account_id,
            at=tx.timestamp,
            window_seconds=settings.shared_device_window_seconds,
        )
    except Exception:
        logger.exception("linked-account lookup failed for alert account %s", tx.account_id)
        return None
    if len(account_ids) < 2:
        return None

    alert_rows = (
        await session.execute(
            select(AlertRow, TransactionRow)
            .join(TransactionRow, TransactionRow.id == AlertRow.transaction_id)
            .where(TransactionRow.account_id.in_(account_ids))
        )
    ).all()
    latest: dict[str, tuple[datetime, int]] = {}
    open_count = 0
    for alert_row, tx_row in alert_rows:
        if alert_row.status == "open":
            open_count += 1
        previous = latest.get(tx_row.account_id)
        stamp = (tx_row.timestamp, alert_row.id)
        if previous is None or stamp > previous:
            latest[tx_row.account_id] = stamp
    return LinkedAccountsOut(
        accounts=[
            LinkedAccountOut(
                account_id=account_id,
                latest_alert_id=latest[account_id][1] if account_id in latest else None,
            )
            for account_id in account_ids
        ],
        shared_device_ids=shared_devices,
        open_alert_count=open_count,
    )


@router.get("/alerts/{alert_id}")
async def get_alert(alert_id: int, session: SessionDep, request: Request) -> AlertDetail:
    alert, tx = await _load_alert(session, alert_id)
    rule_rows = (
        (await session.execute(select(RuleResultRow).where(RuleResultRow.transaction_id == tx.id)))
        .scalars()
        .all()
    )
    history_rows = (
        (
            await session.execute(
                select(TransactionRow)
                .where(
                    TransactionRow.account_id == tx.account_id,
                    TransactionRow.timestamp < tx.timestamp,
                )
                .order_by(TransactionRow.timestamp.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    history = [
        HistoryItem(
            id=row.id,
            amount=_amount_str(row.amount),
            timestamp=row.timestamp,
            risk_score=row.risk_score,
            risk_level=row.risk_level,
            merchant_id=row.merchant_id,
        )
        for row in reversed(history_rows)
    ]
    return AlertDetail(
        alert=item_from_rows(alert, tx),
        transaction=Transaction.model_validate(tx),
        rule_results=[
            RuleResultOut(
                name=row.name, triggered=row.triggered, score=row.score, reason=row.reason
            )
            for row in rule_rows
        ],
        anomaly_score=tx.anomaly_score,
        account_history=history,
        linked_accounts=await _linked_accounts(request, session, tx),
    )


@router.post("/alerts/{alert_id}/resolve")
async def resolve_alert(alert_id: int, body: ResolveBody, session: SessionDep) -> AlertItem:
    alert, tx = await _load_alert(session, alert_id)
    if alert.status != body.status:
        alert.status = body.status
        alert.resolved_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(alert)
    return item_from_rows(alert, tx)


def _model_ready(request: Request) -> bool:
    model: AnomalyModel = request.app.state.anomaly_model
    return bool(model.is_ready)


@router.get("/stats")
async def stats(request: Request, session: SessionDep) -> StatsResponse:
    now = datetime.now(UTC)
    window_10 = now - timedelta(seconds=10)
    window_60 = now - timedelta(seconds=60)
    window_minute = now - timedelta(seconds=60)

    count_10 = (
        await session.execute(
            select(func.count())
            .select_from(TransactionRow)
            .where(TransactionRow.ingested_at >= window_10)
        )
    ).scalar_one()
    total = (await session.execute(select(func.count()).select_from(TransactionRow))).scalar_one()

    stamps = (
        (
            await session.execute(
                select(TransactionRow.ingested_at).where(TransactionRow.ingested_at >= window_60)
            )
        )
        .scalars()
        .all()
    )
    series = [0] * 60
    for stamp in stamps:
        age = (now - stamp).total_seconds()
        if 0 <= age < 60:
            index = 59 - int(age)
            series[index] += 1

    alerts_last_minute = (
        await session.execute(
            select(func.count()).select_from(AlertRow).where(AlertRow.created_at >= window_minute)
        )
    ).scalar_one()

    open_high = (
        await session.execute(
            select(func.count())
            .select_from(AlertRow)
            .where(AlertRow.status == "open", AlertRow.level == "high")
        )
    ).scalar_one()
    open_medium = (
        await session.execute(
            select(func.count())
            .select_from(AlertRow)
            .where(AlertRow.status == "open", AlertRow.level == "medium")
        )
    ).scalar_one()
    tp = (
        await session.execute(
            select(func.count()).select_from(AlertRow).where(AlertRow.status == "true_positive")
        )
    ).scalar_one()
    fp = (
        await session.execute(
            select(func.count()).select_from(AlertRow).where(AlertRow.status == "false_positive")
        )
    ).scalar_one()
    precision = None if (tp + fp) == 0 else tp / (tp + fp)

    return StatsResponse(
        transactions_per_second=count_10 / 10.0,
        series=series,
        alerts_last_minute=int(alerts_last_minute),
        open_alerts=OpenAlerts(high=int(open_high), medium=int(open_medium)),
        resolved=ResolvedCounts(true_positive=int(tp), false_positive=int(fp)),
        precision=precision,
        model_ready=_model_ready(request),
        total_transactions=int(total),
    )
