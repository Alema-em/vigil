"""POST /transactions: validate, store, run rules, score, store results."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts import item_from_rows
from app.config import Settings, get_settings
from app.db import AlertRow, RuleResultRow, TransactionRow, get_session
from app.ml.features import FeatureVector, features_from_redis
from app.ml.model import AnomalyModel
from app.ml.reasons import alert_reasons
from app.models import Transaction
from app.rules import RuleEngine, RuleResult
from app.scoring import RiskAssessment, combine_risk
from app.ws import publish_alert

logger = logging.getLogger(__name__)

router = APIRouter()


def get_rule_engine(request: Request) -> RuleEngine:
    engine: RuleEngine = request.app.state.rule_engine
    return engine


def get_anomaly_model(request: Request) -> AnomalyModel:
    model: AnomalyModel = request.app.state.anomaly_model
    return model


def get_redis(request: Request) -> Redis:
    client: Redis = request.app.state.redis
    return client


SessionDep = Annotated[AsyncSession, Depends(get_session)]
EngineDep = Annotated[RuleEngine, Depends(get_rule_engine)]
ModelDep = Annotated[AnomalyModel, Depends(get_anomaly_model)]
RedisDep = Annotated[Redis, Depends(get_redis)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def _run_rules(engine: RuleEngine, payload: Transaction) -> list[RuleResult]:
    try:
        return await engine.evaluate(payload)
    except Exception:
        logger.exception("rule engine failed for transaction %s", payload.id)
        return []


async def _features(redis: Redis, payload: Transaction) -> FeatureVector:
    try:
        return await features_from_redis(redis, payload)
    except Exception:
        logger.exception("feature extraction failed for transaction %s", payload.id)
        return FeatureVector((0.0, 0.0, 0.0, 0.0, 0.0, 0.0))


def _assess(
    results: list[RuleResult],
    features: FeatureVector,
    model: AnomalyModel,
    settings: Settings,
) -> RiskAssessment:
    try:
        anomaly = model.anomaly_score(features)
    except Exception:
        logger.exception("anomaly scoring failed")
        anomaly = 0.0
    return combine_risk(
        results,
        anomaly,
        ml_signal_scale=settings.risk_ml_signal_scale,
        medium_threshold=settings.risk_medium_threshold,
        high_threshold=settings.risk_high_threshold,
    )


async def _publish_after_commit(redis: Redis, item: dict[str, object]) -> None:
    try:
        await publish_alert(redis, item)
    except Exception:
        logger.exception("failed to publish alert; ingest response is unchanged")


@router.post("/transactions", status_code=201)
async def create_transaction(
    payload: Transaction,
    session: SessionDep,
    engine: EngineDep,
    model: ModelDep,
    redis: RedisDep,
    settings: SettingsDep,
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

    results = await _run_rules(engine, payload)
    features = await _features(redis, payload)
    assessment = _assess(results, features, model, settings)

    row.risk_score = assessment.risk
    row.risk_level = assessment.level
    row.anomaly_score = assessment.anomaly_score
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

    alert_row: AlertRow | None = None
    if assessment.level in ("medium", "high"):
        reasons = alert_reasons(
            assessment.reasons,
            features,
            assessment.anomaly_score,
            means=model.feature_means,
            stds=model.feature_stds,
        )
        alert_row = AlertRow(
            transaction_id=payload.id,
            risk=assessment.risk,
            level=assessment.level,
            reasons=reasons,
            status="open",
        )
        session.add(alert_row)

    await session.commit()

    if alert_row is not None:
        await session.refresh(alert_row)
        await session.refresh(row)
        item = item_from_rows(alert_row, row)
        await _publish_after_commit(redis, item.model_dump(mode="json"))

    return stored
