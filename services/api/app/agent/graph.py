"""Grafo del agente: nodos, aristas condicionales, compilación y checkpointing.

    receive_question ─┬─ (vacía) ──> reject_empty ──> END
                      ├─ (inyección) ─> refuse_injection ──> END
                      ├─ (propuesta sin contestar) ─> settle_memory ─┐
                      │                    (fuera de ámbito) ─> redirect ──> END
                      └─ (válida) ──────────────────────────────────> choose_sources ──> recall_memory
                                                                      ──> (siguiente fuente pendiente)

    query_incidents / query_inventory ─┬─ (ok) ────> answer_from_tool ─┬─> (siguiente fuente)
                                       └─ (fallo) ─> tool_fallback ────┘
    retrieve ─┬─ (con contexto) ─> generate ──────> END
              └─ (sin contexto) ─> no_information ─> END

Las fuentes se consultan de una en una y en el orden del plan, así el trace muestra
cuáles se usaron y cuándo. Sin fuentes pendientes, propose_memory si hay algo que recordar y END.
"""
import sqlite3
from functools import lru_cache

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent import memory, nodes
from app.agent.nodes import CONTRACT_ANSWER
from app.agent.harness import Scope
from app.agent.state import AgentState


SOURCE_NODES = {"incidents": "query_incidents", "inventory": "query_inventory", "rag": "retrieve"}


def after_receive(state: AgentState, config: RunnableConfig) -> str:
    if state["injection"]:
        return "refuse_injection"
    if not state["question"]:
        return "reject_empty"
    context = config.get("configurable", {}).get("memory")
    return "settle_memory" if context and memory.pending(context.session_id) else "choose_sources"


def after_settle(state: AgentState) -> str:
    """La persona puede contestar a la propuesta y, en el mismo mensaje, preguntar otra cosa."""
    return "choose_sources" if state["question"] else END


def finish(state: AgentState) -> str:
    return "propose_memory" if state["memory_proposal"] else END


def after_choose(state: AgentState) -> str:
    if state["scope"] == Scope.MANIPULATION:
        return "refuse_injection"
    return "recall_memory" if state["scope"] == Scope.DOMAIN else "redirect"


def next_source(state: AgentState) -> str:
    return SOURCE_NODES[state["pending"][0]] if state["pending"] else finish(state)


def after_tool(state: AgentState) -> str:
    return "answer_from_tool" if state["tool_result"]["status"] == "ok" else "tool_fallback"


def after_retrieve(state: AgentState) -> str:
    if not state["context"] and CONTRACT_ANSWER in state["answer"]:
        return finish(state)
    return "generate" if state["context"] else "no_information"


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Construye y compila. compile() valida la estructura: una arista a un nodo que no
    existe lanza ValueError aquí, no durante una corrida."""
    builder = StateGraph(AgentState)
    for node in (
        nodes.receive_question, nodes.reject_empty, nodes.refuse_injection, nodes.choose_sources,
        nodes.query_incidents, nodes.query_inventory, nodes.answer_from_tool, nodes.tool_fallback,
        nodes.retrieve, nodes.generate, nodes.no_information,
        nodes.redirect, nodes.settle_memory, nodes.recall_memory, nodes.propose_memory,
    ):
        builder.add_node(node.__name__, node)

    sources = [*SOURCE_NODES.values(), "propose_memory", END]
    builder.add_edge(START, "receive_question")
    builder.add_conditional_edges(
        "receive_question", after_receive,
        ["choose_sources", "settle_memory", "reject_empty", "refuse_injection"],
    )
    builder.add_conditional_edges("settle_memory", after_settle, ["choose_sources", END])
    builder.add_conditional_edges("choose_sources", after_choose, ["recall_memory", "redirect", "refuse_injection"])
    builder.add_conditional_edges("recall_memory", next_source, sources)
    for tool in ("query_incidents", "query_inventory"):
        builder.add_conditional_edges(tool, after_tool, ["answer_from_tool", "tool_fallback"])
    for answered in ("answer_from_tool", "tool_fallback"):
        builder.add_conditional_edges(answered, next_source, sources)
    builder.add_conditional_edges("retrieve", after_retrieve, ["generate", "no_information", "propose_memory", END])
    for answered in ("generate", "no_information"):
        builder.add_conditional_edges(answered, finish, ["propose_memory", END])
    for last in ("reject_empty", "refuse_injection", "redirect", "propose_memory"):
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
