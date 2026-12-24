"""In-process fan-out of live alerts. One Redis subscriber feeds every client."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field


@dataclass(eq=False)
class AlertClient:
    queue: asyncio.Queue[dict[str, object]]
    lagged: bool = False


@dataclass
class AlertHub:
    """Each client has a bounded queue. A slow client drops oldest messages."""

    queue_size: int = 100
    _clients: set[AlertClient] = field(default_factory=set)

    def register(self) -> AlertClient:
        client = AlertClient(queue=asyncio.Queue(maxsize=self.queue_size))
        self._clients.add(client)
        return client

    def unregister(self, client: AlertClient) -> None:
        self._clients.discard(client)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def broadcast(self, message: dict[str, object]) -> None:
        for client in list(self._clients):
            self._enqueue(client, message)

    def _enqueue(self, client: AlertClient, message: dict[str, object]) -> None:
        queue = client.queue
        if queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
            client.lagged = True
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            client.lagged = True
