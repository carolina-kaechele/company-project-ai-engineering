"""Ejecuta el grafo y deja el trace de la corrida, también cuando falla."""
import logging
import time
from datetime import UTC, datetime
from uuid import uuid4

from langgraph.graph.state import CompiledStateGraph

from app.agent.graph import get_graph
from app.agent.traces import save_trace

logger = logging.getLogger(__name__)


class AgentRunError(Exception):
    """Un nodo ha fallado. El detalle está en el trace y en el log, no en el mensaje."""

    def __init__(self, run_id: str, node: str | None):
        super().__init__(f"La corrida {run_id} ha fallado en el nodo {node}")
        self.run_id = run_id
        self.node = node


def run_agent(
    question: str, *, user_id: str | None = None, graph: CompiledStateGraph | None = None
) -> dict:
    """Devuelve el trace: run_id, question, steps (nodo, orden, ms, salida), answer, outcome."""
    graph = graph or get_graph()
    run_id = uuid4().hex
    # thread_id = run_id: los checkpoints de cada corrida se inspeccionan por separado
    config = {"configurable": {"thread_id": run_id}}
    trace: dict = {
        "run_id": run_id,
        "user_id": user_id,
        "question": question,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "steps": [],
        "answer": None,
        "outcome": None,
    }
    clock = time.perf_counter()
    try:
        for update in graph.stream({"question": question}, config, stream_mode="updates"):
            for node, output in update.items():
                now = time.perf_counter()
                trace["steps"].append({
                    "order": len(trace["steps"]) + 1,
                    "node": node,
                    "duration_ms": round((now - clock) * 1000, 1),
                    "output": output,
                })
                clock = now
        final = graph.get_state(config).values
        trace.update(status="completed", answer=final["answer"], outcome=final["outcome"])
    except Exception as error:
        # El último checkpoint dice qué nodo tocaba: es el que ha fallado
        pending = graph.get_state(config).next
        failed = pending[0] if pending else None
        logger.exception("Corrida %s del agente: fallo en el nodo %s", run_id, failed)
        trace.update(status="failed", failed_node=failed, error=type(error).__name__)
        raise AgentRunError(run_id, failed) from None
    finally:
        trace["finished_at"] = datetime.now(UTC).isoformat()
        save_trace(trace)
    return trace
