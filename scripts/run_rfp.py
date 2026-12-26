"""Pasa un PDF por el flujo de RFP e imprime el resultado. No guarda nada.

    uv run --project services/api python scripts/run_rfp.py tests/fixtures/rfp/nexova-request-1.pdf           # modelo real
    uv run --project services/api python scripts/run_rfp.py tests/fixtures/rfp/nexova-request-1.pdf --offline # simulado
"""
import argparse
import sys
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data.pipelines.rfp_intake.drafting import get_drafting_graph  # noqa: E402
from data.pipelines.rfp_intake.intake import get_intake_graph  # noqa: E402
from data.pipelines.rfp_intake.runtime import Runtime  # noqa: E402


class PrintStore:
    """Enseña lo que el flujo guardaría."""

    def set_status(self, _ticket, status, reason=None):
        print(f"→ {status}{f': {reason}' if reason else ''}")

    def save_document(self, _ticket, readability, suspicious):
        print("Legibilidad:", readability, "· sospechoso:", suspicious)

    def save_metadata(self, _ticket, metadata):
        print("Metadatos:", metadata.model_dump_json(indent=1))

    def save_section(self, _ticket, section):
        print("Sección:", section.model_dump_json(indent=1))

    def save_handoff(self, _ticket, handoff):
        print("Resumen:", handoff.summary, "\nPreguntas:", *handoff.open_questions, sep="\n- ")

    def save_draft(self, _ticket, department, status, iteration, draft, evaluation):
        if evaluation is not None:
            print(f"\n== {department}: {status}, intento {iteration}\n{draft.content}\n{evaluation.feedback_for_generator}")

    def other_clients(self, _ticket):
        return []

    def log_node(self, _ticket, run):
        print(f"[{run['agent']}] {run['duration_ms']} ms{' · ' + run['error'] if run['error'] else ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--offline", action="store_true", help="modelo simulado (data/eval/offline_rfp.py)")
    args = parser.parse_args()
    from data.eval.offline_backend import offline

    with offline() if args.offline else nullcontext():
        config = {"configurable": {"runtime": Runtime(store=PrintStore())}}
        result = get_intake_graph().invoke({"ticket_id": "tkt_0000", "pdf": args.pdf.read_bytes()}, config)
        if handoff := result.get("handoff"):
            get_drafting_graph().invoke({"ticket_id": "tkt_0000", "handoff": handoff}, config)


if __name__ == "__main__":
    main()
