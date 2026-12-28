"""Union-find components and Redis-backed linked accounts."""

from datetime import timedelta

from redis.asyncio import Redis

from app.links import UnionFind, components_from_payments, linked_component
from app.rules import SharedDeviceRule
from tests.helpers import T0, make_tx


def test_union_find_joins_and_splits_components() -> None:
    forest = UnionFind()
    forest.union("a", "b")
    forest.union("b", "c")
    forest.add("d")
    assert forest.component("a") == ["a", "b", "c"]
    assert forest.component("d") == ["d"]
    assert forest.find("a") == forest.find("c")
    assert forest.find("a") != forest.find("d")


def test_components_from_payments_use_the_event_time_window() -> None:
    payments = [
        ("acc_a", "dev_1", T0),
        ("acc_b", "dev_1", T0 + timedelta(hours=1)),
        ("acc_c", "dev_2", T0 + timedelta(hours=2)),
        ("acc_d", "dev_1", T0 + timedelta(hours=30)),
    ]
    early = components_from_payments(payments, at=T0 + timedelta(hours=2), window_seconds=24 * 3600)
    assert early["acc_a"][0] == ["acc_a", "acc_b"]
    assert early["acc_a"][1] == ["dev_1"]
    assert early["acc_c"][0] == ["acc_c"]

    later = components_from_payments(
        payments, at=T0 + timedelta(hours=30), window_seconds=24 * 3600
    )
    assert "acc_a" not in later
    assert later["acc_d"][0] == ["acc_d"]


async def test_linked_component_walks_shared_devices(redis: Redis) -> None:
    rule = SharedDeviceRule(redis, window_seconds=24 * 3600)
    await rule.evaluate(make_tx(0, account_id="acc_a", device_id="dev_ring"))
    await rule.evaluate(make_tx(10, account_id="acc_b", device_id="dev_ring"))
    await rule.evaluate(make_tx(20, account_id="acc_c", device_id="dev_other"))
    accounts, devices = await linked_component(
        redis, "acc_a", at=T0 + timedelta(seconds=20), window_seconds=24 * 3600
    )
    assert accounts == ["acc_a", "acc_b"]
    assert devices == ["dev_ring"]


async def test_unlinked_account_is_a_component_of_one(redis: Redis) -> None:
    rule = SharedDeviceRule(redis)
    await rule.evaluate(make_tx(0, account_id="acc_solo", device_id="dev_solo"))
    accounts, devices = await linked_component(redis, "acc_solo", at=T0, window_seconds=24 * 3600)
    assert accounts == ["acc_solo"]
    assert devices == []
