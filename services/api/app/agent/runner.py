"""Ejecuta el grafo y deja el trace de la corrida, también cuando falla."""
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from langgraph.graph.state import CompiledStateGraph

from app.agent import actions
from app.agent.graph import get_graph
from app.agent.harness import guardrail_run
from app.agent.memory import Context
from app.agent.nodes import GenerationAborted
from app.agent.traces import save_trace
from app.services import oauth

logger = logging.getLogger(__name__)

# El agente solo consulta
AGENT_SCOPES = [oauth.TICKETS_READ, oauth.INVENTORY_READ]


class AgentRunError(Exception):
    """Un nodo ha fallado. El detalle está en el trace y en el log, no en el mensaje."""

    def __init__(self, run_id: str, node: str | None):
        super().__init__(f"La corrida {run_id} ha fallado en el nodo {node}")
        self.run_id = run_id
        self.node = node


def run_agent(
    question: str,
    *,
    graph: CompiledStateGraph | None = None,
    thread_id: str | None = None,
    on_token: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    user: dict | None = None,
    session_id: str | None = None,
) -> dict:
    """Devuelve el trace: run_id, question, steps (nodo, orden, ms, salida), answer, outcome.

    Con `on_token` entrega la respuesta según se produce. Si `cancelled()` pasa a True, corta
    la generación y lanza GenerationAborted.

    `user` es quien pregunta: el agente consulta con su rol y su departamento. Sin él, las tools
    no tienen token y responden con el fallback.

    Con `session_id` hay una conversación: solo ahí puede proponer recordar algo.
    """
    graph = graph or get_graph()
    user_id = user["id"] if user else None
    run_id = uuid4().hex
    # Sin hilo propio, thread_id = run_id: cada corrida se inspecciona por separado
    memory = Context(
        session_id=session_id, department_id=user["department_id"], user_id=user["id"], user_name=user["email"]
    ) if user and user.get("department_id") else None
    config = {"configurable": {
        "memory": memory,
        "thread_id": thread_id or run_id, "stream": on_token is not None, "cancelled": cancelled,
        "mcp_token": lambda: oauth.mcp_token(user, oauth.AGENT_CLIENT, AGENT_SCOPES, minutes=1),
    }}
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
    emitted = 0
    state: dict = {}

    def emit(text: str) -> None:
        nonlocal emitted
        if on_token and text:
            emitted += len(text)
            on_token(text)

    clock = time.perf_counter()
    try:
        with guardrail_run(run_id, session_id):
            for mode, chunk in graph.stream(
                {"question": question}, config, stream_mode=["updates", "custom"]
            ):
                if cancelled():
                    raise GenerationAborted
                if mode == "custom":
                    emit(chunk)
                    continue
                for node, output in chunk.items():
                    now = time.perf_counter()
                    trace["steps"].append({
                        "order": len(trace["steps"]) + 1,
                        "node": node,
                        "duration_ms": round((now - clock) * 1000, 1),
                        "output": output,
                    })
                    clock = now
                    state.update(output)
                    if decision := actions.describe(node, output, state):
                        actions.record(run_id, user_id, *decision)
                        actions.audit_action(run_id, user_id, *decision[:2])
                    # Los textos de plantilla (tools, fallbacks) no pasan por el modelo: se
                    # entregan de una vez, solo lo que no se haya entregado ya
                    if answer := output.get("answer"):
                        emit(answer[emitted:])
                        emitted = len(answer)
        final = graph.get_state(config).values
        trace.update(status="completed", answer=final["answer"], outcome=final["outcome"])
    except GenerationAborted:
        trace.update(status="aborted")
        raise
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
