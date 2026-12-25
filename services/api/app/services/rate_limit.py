"""Límite de peticiones con ventana deslizante, en memoria (un solo proceso)."""
import time
from collections import defaultdict, deque
from collections.abc import Callable
from threading import Lock


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        super().__init__(f"Límite superado; reintentar en {retry_after} s")
        self.retry_after = retry_after


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def hit(self, key: str) -> None:
        """Cuenta una petición de `key`. Lanza RateLimitExceeded si ya no le quedan."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > 10_000:  # no crecer sin fin con claves de una sola visita
                for old in [k for k, h in self._hits.items() if not h or h[-1] <= now - self.window]:
                    del self._hits[old]
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                raise RateLimitExceeded(max(1, round(hits[0] + self.window - now)))
            hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# Preguntas a un modelo, por usuario y sumando /agent, /knowledge y el chat. Corta un bucle
# que dispare el gasto; una persona no llega a 20 preguntas por minuto
llm_limiter = RateLimiter(limit=20, window_seconds=60)
