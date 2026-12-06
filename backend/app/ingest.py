"""POST /transactions: validate, store, run the rules, store the rule results."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import RuleResultRow, TransactionRow, get_session
from app.models import Transaction
from app.rules import RuleEngine, RuleResult

logger = logging.getLogger(__name__)

router = APIRouter()


def get_rule_engine(request: Request) -> RuleEngine:
    engine: RuleEngine = request.app.state.rule_engine
    return engine


SessionDep = Annotated[AsyncSession, Depends(get_session)]
EngineDep = Annotated[RuleEngine, Depends(get_rule_engine)]


async def _run_rules(engine: RuleEngine, payload: Transaction) -> list[RuleResult]:
    """Never raises for a rule or Redis problem: the stored transaction must not be lost."""
    try:
        return await engine.evaluate(payload)
    except Exception:
        logger.exception("rule engine failed for transaction %s", payload.id)
        return []


@router.post("/transactions", status_code=201)
async def create_transaction(
    payload: Transaction, session: SessionDep, engine: EngineDep
) -> Transaction:
    row = TransactionRow(
        id=payload.id,
        card_id=payload.card_id,
        account_id=payload.account_id,
        merchant_id=payload.merchant_id,
        merchant_category=payload.merchant_category,
        amount=payload.amount,
        currency=payload.currency,
        lat=payload.lat,
        lon=payload.lon,
        device_id=payload.device_id,
        timestamp=payload.timestamp,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="transaction already exists") from None
    await session.refresh(row)
    stored = Transaction.model_validate(row)

    # The transaction is committed first. Rules run only for a newly stored transaction,
    # so a duplicate post (409) never touches Redis state.
    results = await _run_rules(engine, payload)
    if results:
        session.add_all(
            RuleResultRow(
                transaction_id=payload.id,
                name=result.name,
                triggered=result.triggered,
                score=result.score,
                reason=result.reason,
            )
            for result in results
        )
        await session.commit()
    return stored
