"""Graba los traces que evalúan los evals del agente (tests/pipelines/test_agent_evals.py).

Desde la raíz del monorepo:

    uv run --project services/api python scripts/record_agent_traces.py          # sin red
    uv run --project services/api python scripts/record_agent_traces.py --live   # modelo real

Sin red usa data/eval/offline_backend.py: documentos reales, respuesta literal del corpus.
Con --live hacen falta GEEKS_LLM_API_KEY y Qdrant indexado (como en recall_at_3.py).
Los evals pasan igual sobre unos u otros: el campo "backend" dice cuáles son.
"""
import argparse
import json
import os
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services" / "api")]
OUTPUT = ROOT / "tests" / "pipelines" / "traces"

CASES = {
    "rag-headhunting-fee": "¿Qué tarifa se cobra por el headhunting ejecutivo?",
    "rag-training-price": "¿Cuánto cuesta un programa de formación de 8 semanas?",
    "no-information": "¿Tenéis oficina en Tokio?",
    "empty-question": "   ",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="usa el gateway de 4Geeks y Qdrant")
    live = parser.parse_args().live

    # Datos temporales: grabar no toca los traces ni los checkpoints de desarrollo
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["NEXOVA_DATA_DIR"] = folder
        from langgraph.checkpoint.memory import InMemorySaver

        from app.agent.graph import build_graph
        from app.agent.runner import run_agent
        from data.eval.offline_backend import offline
        from data.process.rag import close_qdrant_client

        graph = build_graph(InMemorySaver())
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with nullcontext() if live else offline():
            for name, question in CASES.items():
                trace = run_agent(question, graph=graph)
                trace = {"case": name, "backend": "live" if live else "offline", **trace}
                (OUTPUT / f"{name}.json").write_text(
                    json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                print(f"{name}: {' → '.join(s['node'] for s in trace['steps'])}")
        if live:
            close_qdrant_client()


if __name__ == "__main__":
    main()
