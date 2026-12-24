"""Slow WebSocket clients drop messages and never block fast ones."""

import asyncio

from app.hub import AlertHub


async def test_slow_client_drops_oldest_and_fast_client_keeps_up() -> None:
    hub = AlertHub(queue_size=2)
    slow = hub.register()
    fast = hub.register()

    received: list[dict[str, object]] = []

    async def drain_fast() -> None:
        for _ in range(5):
            received.append(await fast.queue.get())

    task = asyncio.create_task(drain_fast())
    for index in range(5):
        await hub.broadcast({"type": "alert", "n": index})
        await asyncio.sleep(0)
    await task

    assert [item["n"] for item in received] == [0, 1, 2, 3, 4]
    assert slow.lagged
    leftover = []
    while not slow.queue.empty():
        leftover.append(slow.queue.get_nowait())
    assert len(leftover) == 2
    assert leftover[-1]["n"] == 4
