"""Lo que la API revisa sola, sin que nadie se lo pida: al arrancar y cada diez minutos."""
import logging
from collections.abc import Callable
from threading import Event, Thread

logger = logging.getLogger(__name__)
_SECONDS = 600


def _jobs() -> list[Callable[[], None]]:
    from app.closing import service as closing
    from app.contracts import service as contracts
    from app.onboarding import service as onboarding

    return [onboarding.resume_pending, onboarding.check_deadlines, contracts.check_alerts,
            closing.run_due, closing.resume_distribution]


def start_monitor() -> Event:
    """Devuelve el evento que lo para. Un trabajo que falla no impide los demás."""
    stop = Event()

    def loop() -> None:
        while True:
            for job in _jobs():
                try:
                    job()
                except Exception:
                    logger.exception("Ha fallado una revisión periódica: %s.%s", job.__module__, job.__name__)
            if stop.wait(_SECONDS):
                return

    Thread(target=loop, name="monitor", daemon=True).start()
    return stop
