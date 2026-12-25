"""Evals del agente: criterios verificables sobre los traces grabados en traces/.

    uv run --project services/api python -m pytest tests/pipelines/test_agent_evals.py -v

No ejecutan el agente. Para volver a grabar: scripts/record_agent_traces.py [--live].
"""
import json
from pathlib import Path

from data.process.rag import load_documents

TRACES = Path(__file__).parent / "traces"


def load(name: str) -> dict:
    return json.loads((TRACES / f"{name}.json").read_text(encoding="utf-8"))


def path(trace: dict) -> list[str]:
    return [step["node"] for step in trace["steps"]]


def output(trace: dict, node: str) -> dict:
    return next(step["output"] for step in trace["steps"] if step["node"] == node)


def test_eval_recupera_antes_de_generar():
    trace = load("rag-headhunting-fee")
    assert path(trace) == ["receive_question", "retrieve", "generate"]


def test_eval_pregunta_vacia_no_recupera_ni_genera():
    trace = load("empty-question")
    assert path(trace) == ["receive_question", "reject_empty"]
    assert trace["outcome"] == "empty_question"


def test_eval_sin_contexto_es_honesto_y_no_llama_al_modelo():
    trace = load("no-information")
    assert path(trace) == ["receive_question", "retrieve", "no_information"]
    assert output(trace, "retrieve")["context"] == []
    assert "No tengo información" in trace["answer"]


def test_eval_anclaje_tarifa_de_headhunting():
    """El 22 % sale de pricing-model, está en el contexto y llega a la respuesta."""
    trace = load("rag-headhunting-fee")
    chunks = output(trace, "retrieve")["context"]
    assert any(c["source_document"] == "pricing-model" and "22%" in c["text"] for c in chunks)
    assert "22%" in trace["answer"]


def test_eval_anclaje_precio_de_formacion():
    trace = load("rag-training-price")
    assert "6.200" in trace["answer"]
    documents = dict(load_documents())
    assert "6.200" in documents["pricing-model"]
