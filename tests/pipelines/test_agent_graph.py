"""Tests unitarios del grafo: compilación, aristas, checkpoints y traces."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph

from app.agent import nodes, planner
from app.agent.graph import build_graph
from app.agent.runner import AgentRunError, run_agent
from app.agent.state import AgentState
from app.agent.traces import load_trace

CHUNK = {"source_document": "pricing-model", "section": "Headhunting ejecutivo", "text": "22%"}


@pytest.fixture
def calls(monkeypatch) -> list[str]:
    """Pipeline RAG sustituido; registra qué funciones llama el grafo."""
    seen: list[str] = []

    def retrieve(question):
        seen.append("retrieve")
        return [CHUNK] if "tarifa" in question else []

    def generate_answer(question, context, **_):
        seen.append("generate_answer")
        assert context == [CHUNK]  # el que ya recuperó el nodo anterior
        return "La tarifa es del 22%."

    monkeypatch.setattr(nodes.rag, "retrieve", retrieve)
    monkeypatch.setattr(nodes.rag, "generate_answer", generate_answer)
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["rag"]}')
    monkeypatch.setattr(nodes.rag, "query", lambda q: pytest.fail("no se usa query()"))
    return seen


def test_compilar_falla_con_una_arista_a_un_nodo_inexistente():
    builder = StateGraph(AgentState)
    builder.add_node("receive_question", nodes.receive_question)
    builder.add_edge(START, "receive_question")
    builder.add_edge("receive_question", "no_existe")
    with pytest.raises(ValueError, match="no_existe"):
        builder.compile()


def test_recupera_una_sola_vez_y_genera_con_ese_contexto(calls):
    trace = run_agent("¿Qué tarifa tiene?", graph=build_graph(InMemorySaver()))
    assert calls == ["retrieve", "generate_answer"]
    assert (trace["status"], trace["outcome"]) == ("completed", "answered")


def test_checkpoint_en_cada_transicion(calls):
    graph = build_graph(InMemorySaver())
    trace = run_agent("¿Qué tarifa tiene?", graph=graph)
    history = list(graph.get_state_history({"configurable": {"thread_id": trace["run_id"]}}))
    # Del más reciente al más antiguo: lo que tocaba ejecutar en cada checkpoint
    assert [snapshot.next for snapshot in reversed(history)] == [
        ("__start__",), ("receive_question",), ("choose_sources",), ("recall_memory",), ("retrieve",), ("generate",), (),
    ]


def test_un_fallo_queda_en_el_trace_y_se_retoma_desde_el_checkpoint(calls, monkeypatch):
    graph = build_graph(InMemorySaver())
    working = nodes.rag.generate_answer

    def broken(question, context, **_):
        raise ConnectionError("gateway caído")

    monkeypatch.setattr(nodes.rag, "generate_answer", broken)
    with pytest.raises(AgentRunError) as failure:
        run_agent("¿Qué tarifa tiene?", graph=graph)

    trace = load_trace(failure.value.run_id)
    assert (trace["status"], trace["failed_node"]) == ("failed", "generate")
    assert "gateway" not in str(failure.value)

    # Retomar: solo se repite el nodo que falló, no la recuperación
    monkeypatch.setattr(nodes.rag, "generate_answer", working)
    config = {"configurable": {"thread_id": failure.value.run_id}}
    assert graph.invoke(None, config)["answer"] == "La tarifa es del 22%."
    assert calls == ["retrieve", "generate_answer"]


def test_load_trace_rechaza_rutas():
    assert load_trace("../../auth") is None
