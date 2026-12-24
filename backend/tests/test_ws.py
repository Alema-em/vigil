"""WebSocket stream receives an alert after a flagged payment."""

from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import T0, TEST_DATABASE_URL, transaction_payload


def test_websocket_receives_alert_after_burst(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeAsyncRedis(decode_responses=True)
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setattr("app.main.create_redis_client", lambda _settings: redis)
    with TestClient(app) as client, client.websocket_connect("/ws/alerts") as socket:
        for i in range(8):
            stamp = (T0 + timedelta(seconds=i * 2)).isoformat()
            payload = transaction_payload(timestamp=stamp, card_id="card_ws", account_id="acc_ws")
            response = client.post("/transactions", json=payload)
            assert response.status_code == 201
        message = None
        for _ in range(20):
            incoming = socket.receive_json()
            if incoming.get("type") == "alert":
                message = incoming
                break
        assert message is not None
        assert message["v"] == 1
        assert message["data"]["level"] in {"medium", "high"}
        assert message["data"]["card_id"] == "card_ws"
