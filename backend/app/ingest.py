"""POST /transactions — validate and store a payment."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionRow, get_session
from app.models import Transaction

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post("/transactions", status_code=201)
async def create_transaction(payload: Transaction, session: SessionDep) -> Transaction:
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
    return Transaction.model_validate(row)
