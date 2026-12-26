"""Sustituto sin red del modelo de embeddings, de Qdrant y del LLM, para grabar traces.

Usa los documentos REALES de docs/company-knowledge-base/ y el chunking real de
data/process/rag.py. Lo que cambia es cómo se puntúa y cómo se redacta:

- score = parte de las palabras con contenido de la pregunta que aparece en el chunk,
  pesadas por rareza (0 a 1);
- respuesta = el texto literal de los dos primeros chunks y su línea "Fuente:".

- memoria: solo propone recordar mensajes que empiezan por "En realidad", y solo entiende
  "sí" o "no" al principio de la respuesta.

Sirve para comprobar el flujo y el anclaje sin gastar tokens. No mide la calidad del
modelo real: para eso está `scripts/record_agent_traces.py --live`.
"""
import json
import math
import os
import re
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from data.eval import offline_closing, offline_contracts, offline_onboarding, offline_rfp
from data.pipelines import rag
from data.process.rag import build_chunks

_STOPWORDS = set(
    "a al algo ante como con cual cuando cuanto cuantos cuanta de del desde donde el ella en es "
    "esta este esto hay la las le lo los me mi no nos o para pero por porque que quien se si sin "
    "sobre son su sus te teneis tiene un una uno y ya puedo puede nexova pasa sirve hacer".split()
)


def _stems(text: str) -> set[str]:
    plain = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return {w[:6] for w in re.findall(r"[a-z0-9]+", plain) if len(w) > 1 and w not in _STOPWORDS}


def _search(query: set[str], limit: int) -> list:
    chunks = build_chunks()
    stems = [_stems(chunk.embedding_text()) for chunk in chunks]

    def weight(word: str) -> float:
        return math.log(1 + len(chunks) / (1 + sum(word in s for s in stems)))

    total = sum(weight(w) for w in query) or 1.0
    hits = [
        SimpleNamespace(
            score=sum(weight(w) for w in query & found) / total,
            payload={
                "source_document": chunk.source_document,
                "section": chunk.section,
                "text": chunk.text,
            },
        )
        for chunk, found in zip(chunks, stems, strict=True)
    ]
    return sorted(hits, key=lambda hit: hit.score, reverse=True)[:limit]


def _memory(system: str, message: str) -> str | None:
    """Las dos salidas estructuradas de la memoria del agente (services/api/app/agent/memory.py)."""
    if '"dato"' in message and "edited_fact" in system:
        answer = json.loads(message)["mensaje"].lower()
        decision = "approve" if answer.startswith("sí") else "reject" if answer.startswith("no") else "unclear"
        return json.dumps({"decision": decision, "confidence": 0.9, "edited_fact": None, "rest": ""})
    if "memory_proposal" in system and message.startswith("En realidad "):
        fact = message.removeprefix("En realidad ").split(", no en")[0]
        return json.dumps({"sources": [], "memory_proposal": {
            "kind": "escalation_procedure", "subject": fact.split(" se ")[0].replace(" ahora", ""),
            "fact": fact[0].upper() + fact[1:], "reason": "Simulado sin red",
        }})
    return None


def _generate(messages: list[dict]) -> str:
    """Los dos primeros bloques del CONTEXTO que ha armado build_prompt(), sin añadir nada."""
    for simulated in (offline_closing, offline_contracts, offline_onboarding, offline_rfp):
        if (reply := simulated.respond(messages[0]["content"], messages[1]["content"])) is not None:
            return reply
    if (structured := _memory(messages[0]["content"], messages[-1]["content"])) is not None:
        return structured
    if "CONTEXTO:\n" not in messages[-1]["content"]:
        # El planificador también usa este modelo; sin red deciden sus reglas
        raise ConnectionError("sin red: no hay modelo que elija las fuentes")
    documents = re.findall(r"<documento>\n(.*?)\n</documento>", messages[-1]["content"], re.S)
    blocks = [document.split("\n", 1) for document in documents[:2]]
    text = "\n\n".join(body for _, body in blocks)
    return f"{text}\n\nFuente: {'; '.join(header.strip('[]') for header, _ in blocks)}"


def _generate_stream(messages: list[dict]) -> Iterator[str]:
    """La misma respuesta, palabra a palabra. OFFLINE_TOKEN_DELAY simula lo que tarda el
    modelo (los tests e2e la usan para poder interrumpir a media respuesta)."""
    delay = float(os.environ.get("OFFLINE_TOKEN_DELAY", "0"))
    for word in re.findall(r"\S+\s*", _generate(messages)):
        time.sleep(delay)
        yield word


@contextmanager
def offline() -> Iterator[None]:
    with (
        patch.object(rag, "embed", _stems),
        patch.object(rag, "_search", _search),
        patch.object(rag, "_generate", _generate),
        patch.object(rag, "_generate_stream", _generate_stream),
    ):
        yield
