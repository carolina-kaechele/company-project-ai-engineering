"""Estado del grafo: lo mínimo que un nodo necesita para decidir el siguiente paso.

No lleva el historial de la conversación: cada pregunta se responde sola con lo
recuperado o consultado, así que arrastrarlo solo gastaría tokens.
"""
from typing import Literal, TypedDict

Source = Literal["incidents", "inventory", "rag"]
Outcome = Literal["answered", "refused", "empty_question", "no_information", "tool_fallback", "partial"]


class AgentState(TypedDict, total=False):
    question: str
    # Patrón de inyección encontrado en la pregunta (guardrails.py)
    injection: str | None
    # Ámbito de la pregunta (harness.Scope) y, si es casual, la respuesta breve
    scope: str
    casual_reply: str
    # Plan de esta pregunta: qué fuentes faltan por consultar, en orden, y con qué argumentos
    pending: list[Source]
    decided_by: Literal["model", "rules"]
    ticket_query: dict
    inventory_query: dict
    rag_query: str
    # Memoria (memory.py): lo que se propone recordar al acabar y lo que ya se recuerda
    memory_proposal: dict | None
    memories: list[dict]
    # Resultado de la última tool; su `status` elige entre responder y el fallback
    tool_result: dict
    # Payloads que devuelve retrieve() (documento, sección y texto)
    context: list[dict]
    # Documentos apartados por llevar instrucciones dentro
    quarantined: list[str]
    answer: str
    outcome: Outcome | None
