"""Contesta una duda con el material oficial, o dice que no está."""
import logging
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from app.agent.harness import _numbers, find_leak
from app.agent.tools import plain
from app.onboarding import material
from data.pipelines.rfp_intake.llm import AgentError, ask_json

logger = logging.getLogger(__name__)
ROLE = "asistente_incorporaciones"
_INSTRUCTIONS = """\
Una persona que acaba de entrar en Nexova tiene una duda. En el documento van su duda y las secciones \
del material oficial que más se le parecen, numeradas.
Contéstala SOLO con lo que dicen esas secciones, en una a tres frases y tuteando.
Si no la contestan del todo, o tendrías que suponer algo, devuelve covered=false. Es lo correcto: \
la contestará una persona.
JSON: {"covered": bool, "section": número o null, "quote": "frase literal de esa sección que lo demuestra" o null, \
"answer": "..." o null}"""


class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    covered: bool
    section: int | None = None
    quote: str | None = Field(default=None, max_length=600)
    answer: str | None = Field(default=None, max_length=1200)


class Answer(NamedTuple):
    text: str
    source: str


def _flat(text: str) -> str:
    return " ".join(plain(text).replace("*", "").split())


def answer(question: str, position: str) -> Answer | None:
    """None: no está en el material, o no se puede demostrar que esté."""
    found = material.search(question, position)
    if not found:
        return None
    sections = "\n\n".join(f"[{i}] {s.document} · {s.title}\n{s.text}" for i, s in enumerate(found, 1))
    try:
        reply = ask_json(ROLE, _INSTRUCTIONS, f"DUDA: {question}\n\nSECCIONES:\n{sections}", _Reply)
    except AgentError:
        logger.warning("El modelo no ha podido contestar una duda de incorporación")
        return None
    if not (reply.covered and reply.answer and reply.quote and reply.section and 1 <= reply.section <= len(found)):
        return None
    section = found[reply.section - 1]
    # La cita tiene que estar de verdad en esa sección, y las cifras también
    quote = _flat(reply.quote)
    proven = len(quote) >= 10 and quote in _flat(section.text)
    if not proven or not _numbers(reply.answer) <= _numbers(f"{section.title} {section.text}") or find_leak(reply.answer):
        return None
    return Answer(reply.answer, f"{section.document} · {section.title}")
