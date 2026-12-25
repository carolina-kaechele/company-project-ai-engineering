"""Pub/sub en memoria: quien publica no sabe quién escucha, ni cuántos son.

Vale para un solo proceso (uvicorn sin --workers). Con varios, publish() y subscribe()
son las únicas funciones que habría que llevar a Redis.
"""
import asyncio
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
from typing import Any

# Un consumidor que no lee no puede acumular mensajes sin fin
MAX_PENDING = 1000


class SubscriberTooSlow(Exception):
    """La cola del suscriptor se llenó: debe cerrar y volver a sincronizarse."""


class Subscription:
    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_PENDING)
        self._overflow = False

    def _put(self, message: Any) -> None:
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            self._overflow = True

    def deliver(self, message: Any) -> None:
        # Los endpoints síncronos publican desde otro hilo
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._put, message)

    async def get(self) -> Any:
        if self._overflow:
            raise SubscriberTooSlow
        return await self._queue.get()


class PubSub:
    def __init__(self) -> None:
        self._channels: dict[str, set[Subscription]] = defaultdict(set)
        self._lock = Lock()

    def publish(self, channel: str, message: Any) -> None:
        with self._lock:
            subscribers = list(self._channels.get(channel, ()))
        for subscription in subscribers:
            subscription.deliver(message)

    @contextmanager
    def subscribe(self, channel: str) -> Iterator[Subscription]:
        subscription = Subscription()
        with self._lock:
            self._channels[channel].add(subscription)
        try:
            yield subscription
        finally:
            with self._lock:
                self._channels[channel].discard(subscription)
                if not self._channels[channel]:
                    del self._channels[channel]

    def subscribers(self, channel: str) -> int:
        with self._lock:
            return len(self._channels.get(channel, ()))


pubsub = PubSub()
