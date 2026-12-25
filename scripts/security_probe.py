"""Mide H4 contra una API de verdad, en local: cuánta memoria gasta un desconocido y cuánto
tarda la API en contestar a los demás mientras analiza un CSV grande.

    uv run --project services/api python scripts/security_probe.py

Arranca su propia API con datos temporales, solo en 127.0.0.1. Requiere Linux o WSL (lee /proc).
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

API_DIR = Path(__file__).resolve().parents[1] / "services" / "api"
PORT = 8299
BASE = f"http://127.0.0.1:{PORT}"
SETUP = """
import uvicorn
from app.auth_models import UserCreate
from app.main import app
from app.services.users import create_user
create_user(UserCreate(email="probe@example.com", password="Password123"))
uvicorn.run(app, port=%d, log_level="error")
""" % PORT


def peak_mb(pid: int) -> int:
    status = Path(f"/proc/{pid}/status").read_text()
    return int(status.split("VmHWM:")[1].split()[0]) // 1024


def main() -> None:
    data = tempfile.mkdtemp(prefix="nexova-probe-")
    env = {
        **os.environ, "SECRET_KEY": "solo-para-medir-0123456789-abcdef", "DATABASE_URL": f"sqlite:///{data}/p.db",
        "NEXOVA_DATA_DIR": data,
    }
    api = subprocess.Popen([sys.executable, "-c", SETUP], cwd=API_DIR, env=env)
    try:
        with httpx.Client(base_url=BASE, timeout=120) as http:
            for _ in range(100):
                try:
                    http.get("/api/health")
                    break
                except httpx.TransportError:
                    time.sleep(0.2)

            login = http.post("/auth/login", data={"username": "probe@example.com", "password": "Password123"})
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            rows = (API_DIR.parents[1] / "scripts" / "incidents-nexova.csv").read_text(encoding="utf-8-sig")
            head, body = rows.split("\n", 1)
            csv = (head + "\n" + body * (45_000_000 // len(body))).encode()
            worst, stop = 0.0, threading.Event()

            def others() -> None:
                nonlocal worst
                with httpx.Client(base_url=BASE, timeout=120) as other:
                    while not stop.is_set():
                        start = time.perf_counter()
                        other.get("/api/health")
                        worst = max(worst, time.perf_counter() - start)
                        time.sleep(0.01)

            thread = threading.Thread(target=others)
            thread.start()
            res = http.post("/api/incidents/analyze", files={"file": ("g.csv", csv, "text/csv")}, headers=headers)
            stop.set()
            thread.join()
            print(f"Analizar un CSV de {len(csv) // 10**6} MB: {res.status_code}. "
                  f"Peor espera de otra persona mientras tanto: {worst:.2f} s")

            before = peak_mb(api.pid)
            try:
                status = http.post(
                    "/auth/forgot-password", content=b'{"email": "' + b"a" * 200_000_000 + b'"}',
                    headers={"Content-Type": "application/json"},
                ).status_code
            except httpx.TransportError:
                status = "conexión cortada por la API"
            print(f"Desconocido envía 200 MB: {status}. Memoria máxima de la API: {before} → {peak_mb(api.pid)} MB")
    finally:
        api.terminate()
        api.wait()


if __name__ == "__main__":
    main()
