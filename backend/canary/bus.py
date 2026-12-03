import asyncio

QUEUE = 1000  # §11: bounded client queues; a slow client is dropped


class Bus:
    def __init__(self) -> None:
        self.queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE)
        self.queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.queues.discard(q)

    def publish(self, event: str, data: dict) -> None:
        for q in list(self.queues):
            try:
                q.put_nowait((event, data))
            except asyncio.QueueFull:
                self.queues.discard(q)  # its stream ends when it notices
