"""Servidor uvicorn real en un hilo: TestClient no entrega un stream hasta que termina."""
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import uvicorn

from app.main import app


@contextmanager
def live_server() -> Iterator[int]:
    """Puerto del servidor. lifespan off: las tablas las crea la fixture clean_db."""
    server = uvicorn.Server(uvicorn.Config(
        app, port=0, log_level="warning", lifespan="off", timeout_graceful_shutdown=1,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join(timeout=5)
