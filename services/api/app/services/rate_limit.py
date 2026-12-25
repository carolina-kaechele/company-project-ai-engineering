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

    def forgive(self, key: str) -> None:
        """Devuelve la última petición: no era un fallo."""
        with self._lock:
            if self._hits.get(key):
                self._hits[key].pop()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# Preguntas a un modelo, por usuario y sumando /agent, /knowledge y el chat. Corta un bucle
# que dispare el gasto; una persona no llega a 20 preguntas por minuto
llm_limiter = RateLimiter(limit=20, window_seconds=60)


class AttemptLimiter:
    """Intentos por persona atacada y por origen: `check` cuenta uno y `forgive` lo devuelve.

    La clave estrecha lleva el origen además del email: solo con el email, cualquiera podría
    dejar fuera a otra persona fallando en su nombre. La ancha corta a quien prueba muchas
    cuentas desde el mismo sitio."""

    def __init__(self, per_target: int, per_origin: int, window_seconds: float):
        self.target = RateLimiter(per_target, window_seconds)
        self.origin = RateLimiter(per_origin, window_seconds)

    def check(self, origin: str, target: str) -> None:
        self.origin.hit(origin)
        self.target.hit(f"{origin}|{target.lower()[:320]}")

    def forgive(self, origin: str, target: str) -> None:
        self.origin.forgive(origin)
        self.target.forgive(f"{origin}|{target.lower()[:320]}")

    def reset(self) -> None:
        self.target.reset()
        self.origin.reset()


MINUTE, HOUR = 60, 3600

login_limiter = AttemptLimiter(per_target=5, per_origin=30, window_seconds=15 * MINUTE)
# Cada petición manda un email de verdad e invalida el enlace anterior
recovery_limiter = AttemptLimiter(per_target=3, per_origin=10, window_seconds=HOUR)
# Quien ha robado una sesión no puede adivinar la contraseña actual, por usuario
password_check_limiter = RateLimiter(limit=5, window_seconds=15 * MINUTE)
# Sin sesión y escriben en la base de datos, por origen
signup_limiter = RateLimiter(limit=10, window_seconds=HOUR)
oauth_limiter = RateLimiter(limit=20, window_seconds=MINUTE)
# Secretos de clientes OAuth que no aciertan
client_limiter = AttemptLimiter(per_target=10, per_origin=100, window_seconds=15 * MINUTE)
# Cualquier POST, PUT, PATCH o DELETE del backoffice, por usuario
write_limiter = RateLimiter(limit=60, window_seconds=MINUTE)

ALL_LIMITERS = (
    llm_limiter, login_limiter, recovery_limiter, password_check_limiter, signup_limiter,
    oauth_limiter, client_limiter, write_limiter,
)
