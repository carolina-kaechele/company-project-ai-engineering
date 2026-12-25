"""Grafo del agente: nodos, aristas condicionales, compilación y checkpointing.

    receive_question ─┬─ (vacía) ──> reject_empty ──> END
                      └─ (válida) ─> retrieve ─┬─ (con contexto) ─> generate ──> END
                                               └─ (sin contexto) ─> no_information ──> END
"""
import sqlite3
from functools import lru_cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent import nodes
from app.agent.state import AgentState


def after_receive(state: AgentState) -> str:
    return "retrieve" if state["question"] else "reject_empty"


def after_retrieve(state: AgentState) -> str:
    return "generate" if state["context"] else "no_information"


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Construye y compila. compile() valida la estructura: un nodo inalcanzable o una
    arista a un nodo que no existe lanza ValueError aquí, no durante una corrida."""
    builder = StateGraph(AgentState)
    builder.add_node("receive_question", nodes.receive_question)
    builder.add_node("reject_empty", nodes.reject_empty)
    builder.add_node("retrieve", nodes.retrieve)
    builder.add_node("generate", nodes.generate)
    builder.add_node("no_information", nodes.no_information)

    builder.add_edge(START, "receive_question")
    builder.add_conditional_edges("receive_question", after_receive, ["retrieve", "reject_empty"])
    builder.add_conditional_edges("retrieve", after_retrieve, ["generate", "no_information"])
    for last in ("reject_empty", "generate", "no_information"):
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
