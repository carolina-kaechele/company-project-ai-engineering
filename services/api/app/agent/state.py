"""Estado del grafo: lo mínimo que un nodo necesita para decidir el siguiente paso.

No lleva el historial de la conversación: cada pregunta se responde sola con lo
recuperado de la base de conocimiento, así que arrastrarlo solo gastaría tokens.
"""
from typing import Literal, TypedDict

Outcome = Literal["answered", "empty_question", "no_information"]


class AgentState(TypedDict, total=False):
    question: str
    # Payloads que devuelve retrieve() (documento, sección y texto)
    context: list[dict]
    answer: str
    outcome: Outcome
