"""Grafo del agente: nodos, aristas condicionales, compilación y checkpointing.

    receive_question ─┬─ (vacía) ──> reject_empty ──> END
                      ├─ (inyección) ─> refuse_injection ──> END
                      └─ (válida) ─> choose_sources ──> (siguiente fuente pendiente)

    query_incidents / query_inventory ─┬─ (ok) ────> answer_from_tool ─┬─> (siguiente fuente)
                                       └─ (fallo) ─> tool_fallback ────┘
    retrieve ─┬─ (con contexto) ─> generate ──────> END
              └─ (sin contexto) ─> no_information ─> END

Las fuentes se consultan de una en una y en el orden del plan, así el trace muestra
cuáles se usaron y cuándo. Sin fuentes pendientes, END.
"""
import sqlite3
from functools import lru_cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent import nodes
from app.agent.state import AgentState


SOURCE_NODES = {"incidents": "query_incidents", "inventory": "query_inventory", "rag": "retrieve"}


def after_receive(state: AgentState) -> str:
    if state["injection"]:
        return "refuse_injection"
    return "choose_sources" if state["question"] else "reject_empty"


def next_source(state: AgentState) -> str:
    return SOURCE_NODES[state["pending"][0]] if state["pending"] else END


def after_tool(state: AgentState) -> str:
    return "answer_from_tool" if state["tool_result"]["status"] == "ok" else "tool_fallback"


def after_retrieve(state: AgentState) -> str:
    return "generate" if state["context"] else "no_information"


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Construye y compila. compile() valida la estructura: una arista a un nodo que no
    existe lanza ValueError aquí, no durante una corrida."""
    builder = StateGraph(AgentState)
    for node in (
        nodes.receive_question, nodes.reject_empty, nodes.refuse_injection, nodes.choose_sources,
        nodes.query_incidents, nodes.query_inventory, nodes.answer_from_tool, nodes.tool_fallback,
        nodes.retrieve, nodes.generate, nodes.no_information,
    ):
        builder.add_node(node.__name__, node)

    sources = [*SOURCE_NODES.values(), END]
    builder.add_edge(START, "receive_question")
    builder.add_conditional_edges(
        "receive_question", after_receive, ["choose_sources", "reject_empty", "refuse_injection"]
    )
    builder.add_conditional_edges("choose_sources", next_source, sources)
    for tool in ("query_incidents", "query_inventory"):
        builder.add_conditional_edges(tool, after_tool, ["answer_from_tool", "tool_fallback"])
    for answered in ("answer_from_tool", "tool_fallback"):
        builder.add_conditional_edges(answered, next_source, sources)
    builder.add_conditional_edges("retrieve", after_retrieve, ["generate", "no_information"])
    for last in ("reject_empty", "refuse_injection", "generate", "no_information"):
        builder.add_edge(last, END)
    return builder.compile(checkpointer=checkpointer)


@lru_cache(maxsize=1)
def get_graph() -> CompiledStateGraph:
    """Grafo de la API, con los checkpoints en services/api/data/agent-checkpoints.sqlite.

    main.py lo llama al arrancar: si la estructura está mal, la API no arranca.
    """
    from app.database import DATA_DIR

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA_DIR / "agent-checkpoints.sqlite", check_same_thread=False)
    return build_graph(SqliteSaver(connection))
