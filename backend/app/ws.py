"""WebSocket live alert stream and the process-wide Redis subscriber."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis

from app.hub import AlertClient, AlertHub

logger = logging.getLogger(__name__)

router = APIRouter()

ALERT_CHANNEL = "vigil:alerts"
PING_SECONDS = 20.0


async def publish_alert(redis: Redis, item: dict[str, Any]) -> None:
    envelope = {"type": "alert", "v": 1, "data": item}
    await redis.publish(ALERT_CHANNEL, json.dumps(envelope, default=str))


async def run_subscriber(redis: Redis, hub: AlertHub) -> None:
    pubsub = redis.pubsub()
    await pubsub.subscribe(ALERT_CHANNEL)
    try:
        async for raw in pubsub.listen():
            if raw is None or raw.get("type") != "message":
                continue
            payload = raw.get("data")
            if isinstance(payload, bytes):
                payload = payload.decode()
            try:
                message = json.loads(payload)
            except (TypeError, json.JSONDecodeError):
                logger.warning("ignored malformed alert pubsub payload")
                continue
            if isinstance(message, dict):
                await hub.broadcast(message)
    except asyncio.CancelledError:
        raise
    finally:
        try:
            await pubsub.unsubscribe(ALERT_CHANNEL)
            await pubsub.aclose()
        except Exception:
            logger.exception("failed to close alert pubsub")


async def _next_payload(client: AlertClient) -> dict[str, object]:
    if client.lagged:
        client.lagged = False
        return {"type": "lagged"}
    return await client.queue.get()


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket) -> None:
    await websocket.accept()
    hub: AlertHub = websocket.app.state.alert_hub
    client = hub.register()
    try:
        while True:
            try:
                payload = await asyncio.wait_for(_next_payload(client), timeout=PING_SECONDS)
            except TimeoutError:
                payload = {"type": "ping"}
            await websocket.send_json(payload)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("alert websocket closed with error")
    finally:
        hub.unregister(client)
