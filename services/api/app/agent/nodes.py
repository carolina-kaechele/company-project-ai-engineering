"""Nodos del agente. Una responsabilidad por nodo; cada uno devuelve solo lo que cambia.

`retrieve` y `generate` llaman por separado a rag.retrieve() y rag.generate_answer().
Nunca a rag.query(), que volvería a recuperar y escondería el flujo en un solo paso.
"""
import sys
from pathlib import Path

from app.agent.state import AgentState

# services/api/app/agent/nodes.py → raíz del monorepo (para importar data/)
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from data.pipelines import rag  # noqa: E402

EMPTY_QUESTION_ANSWER = "No he recibido ninguna pregunta. Escríbela y te ayudo."
NO_INFORMATION_ANSWER = (
    "No tengo información sobre eso en la base de conocimiento de Nexova. "
    "Consúltalo con un account manager senior."
)


def receive_question(state: AgentState) -> AgentState:
    """Limpia la pregunta y borra lo que quedara de una corrida anterior del mismo hilo."""
    return {
        "question": (state.get("question") or "").strip(),
        "context": [],
        "answer": "",
    }


def reject_empty(_state: AgentState) -> AgentState:
    return {"answer": EMPTY_QUESTION_ANSWER, "outcome": "empty_question"}


def retrieve(state: AgentState) -> AgentState:
    return {"context": rag.retrieve(state["question"])}


def generate(state: AgentState) -> AgentState:
    return {
        "answer": rag.generate_answer(state["question"], state["context"]),
        "outcome": "answered",
    }


def no_information(_state: AgentState) -> AgentState:
    """Nada superó min_score: se dice, en vez de forzar al modelo con un contexto vacío."""
    return {"answer": NO_INFORMATION_ANSWER, "outcome": "no_information"}
