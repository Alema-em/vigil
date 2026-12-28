"""Alert creation, pagination, resolve, stats and ingest side effects."""

from datetime import timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.db import AlertRow, get_session_factory
from tests.helpers import T0, transaction_payload


def _payload(offset: float, **overrides: object) -> dict[str, object]:
    stamp = (T0 + timedelta(seconds=offset)).isoformat()
    return transaction_payload(timestamp=stamp, **overrides)


async def _alert_count() -> int:
    async with get_session_factory()() as session:
        return int((await session.execute(select(func.count()).select_from(AlertRow))).scalar_one())


async def _burst(client: AsyncClient, n: int = 8, card: str = "card_alert") -> list[str]:
    ids: list[str] = []
    for i in range(n):
        payload = _payload(i * 2, card_id=card, account_id="acc_alert")
        response = await client.post("/transactions", json=payload)
        assert response.status_code == 201
        ids.append(str(payload["id"]))
    return ids


async def test_low_risk_creates_no_alert(client: AsyncClient) -> None:
    assert (await client.post("/transactions", json=_payload(0))).status_code == 201
    assert await _alert_count() == 0


async def test_medium_or_high_creates_one_alert(client: AsyncClient) -> None:
    await _burst(client)
    assert await _alert_count() >= 1
    listing = await client.get("/alerts")
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items
    assert items[0]["level"] in {"medium", "high"}
    assert items[0]["reasons"]


async def test_duplicate_post_creates_no_alert(client: AsyncClient) -> None:
    payload = _payload(0)
    assert (await client.post("/transactions", json=payload)).status_code == 201
    before = await _alert_count()
    assert (await client.post("/transactions", json=payload)).status_code == 409
    assert await _alert_count() == before


async def test_pagination_cursor_and_filters(client: AsyncClient) -> None:
    await _burst(client, n=12, card="card_page")
    first = await client.get("/alerts", params={"limit": 2})
    body = first.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"] == body["items"][-1]["id"]
    second = await client.get("/alerts", params={"limit": 2, "cursor": body["next_cursor"]})
    ids_first = {item["id"] for item in body["items"]}
    ids_second = {item["id"] for item in second.json()["items"]}
    assert ids_first.isdisjoint(ids_second)
    assert all(item["id"] < body["next_cursor"] for item in second.json()["items"])

    high = await client.get("/alerts", params={"level": "high"})
    assert all(item["level"] == "high" for item in high.json()["items"])
    opened = await client.get("/alerts", params={"status": "open"})
    assert all(item["status"] == "open" for item in opened.json()["items"])


async def test_alert_detail_includes_history(client: AsyncClient) -> None:
    ids = await _burst(client, n=8, card="card_detail")
    listing = (await client.get("/alerts")).json()["items"]
    alert_id = listing[0]["id"]
    detail = await client.get(f"/alerts/{alert_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["transaction"]["id"] in ids
    assert "rule_results" in body
    assert "account_history" in body
    assert "linked_accounts" in body
    missing = await client.get("/alerts/999999")
    assert missing.status_code == 404


async def test_alert_detail_lists_linked_accounts(client: AsyncClient) -> None:
    for index in range(4):
        payload = _payload(
            index * 30,
            account_id=f"acc_link_{index}",
            card_id=f"card_link_{index}",
            device_id="dev_link_ring",
            amount="400.00",
        )
        assert (await client.post("/transactions", json=payload)).status_code == 201
    listing = (await client.get("/alerts")).json()["items"]
    ring_alerts = [item for item in listing if item["account_id"].startswith("acc_link_")]
    assert ring_alerts
    detail = (await client.get(f"/alerts/{ring_alerts[0]['id']}")).json()
    linked = detail["linked_accounts"]
    assert linked is not None
    account_ids = {row["account_id"] for row in linked["accounts"]}
    assert len(account_ids) >= 2
    assert "dev_link_ring" in linked["shared_device_ids"]
    assert linked["open_alert_count"] >= 1


async def test_resolve_flow_idempotent_and_validated(client: AsyncClient) -> None:
    await _burst(client, n=8, card="card_resolve")
    alert_id = (await client.get("/alerts")).json()["items"][0]["id"]
    bad = await client.post(f"/alerts/{alert_id}/resolve", json={"status": "open"})
    assert bad.status_code == 422
    missing = await client.post("/alerts/999999/resolve", json={"status": "true_positive"})
    assert missing.status_code == 404
    first = await client.post(f"/alerts/{alert_id}/resolve", json={"status": "true_positive"})
    assert first.status_code == 200
    assert first.json()["status"] == "true_positive"
    again = await client.post(f"/alerts/{alert_id}/resolve", json={"status": "true_positive"})
    assert again.status_code == 200
    assert again.json()["status"] == "true_positive"


async def test_stats_precision_and_counts(client: AsyncClient) -> None:
    await client.post("/transactions", json=_payload(0, card_id="card_stats"))
    empty = await client.get("/stats")
    assert empty.status_code == 200
    body = empty.json()
    assert body["precision"] is None
    assert len(body["series"]) == 60
    assert body["total_transactions"] >= 1
    assert "model_ready" in body

    await _burst(client, n=8, card="card_stats_burst")
    alerts = (await client.get("/alerts")).json()["items"]
    assert alerts
    await client.post(f"/alerts/{alerts[0]['id']}/resolve", json={"status": "true_positive"})
    if len(alerts) > 1:
        await client.post(f"/alerts/{alerts[1]['id']}/resolve", json={"status": "false_positive"})
        expected = 0.5
    else:
        expected = 1.0
    stats = (await client.get("/stats")).json()
    assert stats["precision"] == pytest.approx(expected)
    assert stats["resolved"]["true_positive"] >= 1


async def test_publish_failure_does_not_fail_ingest(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("redis publish down")

    monkeypatch.setattr("app.ingest.publish_alert", boom)
    await _burst(client, n=8, card="card_pub")
    listing = await client.get("/alerts")
    assert listing.status_code == 200
    assert listing.json()["items"]
    # A later normal post still succeeds.
    later = await client.post(
        "/transactions", json=_payload(100, card_id="card_pub_ok", account_id="acc_ok")
    )
    assert later.status_code == 201
    assert UUID(later.json()["id"])
