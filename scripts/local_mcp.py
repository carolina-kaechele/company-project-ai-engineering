"""Arranca la API y el servidor MCP de verdad, para los tests y para grabar traces.

La API corre en un hilo de este proceso, así que ve los mismos datos en memoria; el servidor
MCP, en el suyo, como en producción. Solo en 127.0.0.1.
"""
import os
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SECRET = "secreto-solo-para-tests"
API_PORT, MCP_PORT = 8310, 8311
# Antes de importar app: son los valores con los que se firman y se validan los tokens
ENV = {
    "OAUTH_ISSUER": f"http://127.0.0.1:{API_PORT}",
    "MCP_URL": f"http://127.0.0.1:{MCP_PORT}/mcp",
    "MCP_RESOURCE": f"http://127.0.0.1:{MCP_PORT}/mcp",
}


_key: dict = {}


def register_server(secret: str = SECRET) -> None:
    """El cliente OAuth del servidor MCP, con el secreto de aquí en vez de uno al azar, y siempre
    la misma clave de firma: el servidor MCP la guarda y no la vuelve a pedir en 30 segundos."""
    from app.database import oauth_clients_table, oauth_keys_table
    from app.services import oauth

    if _key:
        oauth_keys_table.truncate()
        oauth_keys_table.insert(_key)
    else:
        _key.update(oauth._signing_key())
    oauth.save_client(oauth.EXCHANGE_CLIENT, [], None)
    oauth_clients_table.update(
        {"secret_hash": oauth._hash(secret)}, oauth.C.client_id == oauth.EXCHANGE_CLIENT
    )


@contextmanager
def local_mcp(log: Path | None = None) -> Iterator[None]:
    import uvicorn
    from app.main import app

    api = uvicorn.Server(uvicorn.Config(app, port=API_PORT, log_level="error"))
    thread = threading.Thread(target=api.run, daemon=True)
    thread.start()
    env = {
        **{k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
        "NEXOVA_API_URL": ENV["OAUTH_ISSUER"], "MCP_RESOURCE": ENV["MCP_RESOURCE"],
        "MCP_CLIENT_SECRET": SECRET, "PORT": str(MCP_PORT),
    }
    with open(log or os.devnull, "w", encoding="utf-8") as output:
        server = subprocess.Popen(
            ["uv", "run", "--project", str(ROOT / "mcps" / "company-tools"), "nexova-mcp"],
            env=env, stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(240):
                try:
                    httpx.get(ENV["MCP_URL"])
                    break
                except httpx.TransportError:
                    if server.poll() is not None:
                        raise RuntimeError("El servidor MCP no ha arrancado") from None
                    time.sleep(0.25)
            yield
        finally:
            server.terminate()
            server.wait()
            api.should_exit = True
            thread.join(timeout=5)
