"""Traces del agente: un archivo JSON por corrida, consultable después.

services/api/data/agent-traces/<run_id>.json (fuera de git, como el resto de data/).
"""
import json
import re
from pathlib import Path

_RUN_ID = re.compile(r"^[0-9a-f]{32}$")


def _traces_dir() -> Path:
    from app.database import DATA_DIR

    return DATA_DIR / "agent-traces"


def save_trace(trace: dict) -> None:
    folder = _traces_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{trace['run_id']}.json"
    path.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_trace(run_id: str) -> dict | None:
    # El id acaba en una ruta: solo se acepta el formato que genera run_agent()
    if not _RUN_ID.match(run_id):
        return None
    path = _traces_dir() / f"{run_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
