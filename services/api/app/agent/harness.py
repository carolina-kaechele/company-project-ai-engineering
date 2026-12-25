"""Harness del agente: las capas entre la persona y el modelo. Diseño: docs/agent/harness.md

    entrada → inspect_input ─→ modelo ─→ OutputGuard → salida
                               ↑
      documentos → isolate_context

Todo es código, sin modelo: da siempre lo mismo y se puede probar. El modelo solo ayuda como
segunda opinión con el ámbito (planner.Plan.scope), y nunca puede relajar lo que dice este código.

Cada bloqueo se registra con el tipo de fallo que evita: de seguridad, de contenido o estructural.
"""
import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import Column, DateTime, func
from sqlmodel import Field, Session, SQLModel, select

from app.agent.guardrails import find_injection
from app.agent.prompts import SUPPORT_PROMPT
from app.agent.tools import plain

logger = logging.getLogger("nexova.agent.guardrails")


class Failure(StrEnum):
    SECURITY = "security"  # quieren que deje de obedecer a sus instrucciones
    CONTENT = "content"  # fuera de su ámbito, dato sensible o inventado
    STRUCTURAL = "structural"  # una salida sin la forma esperada


class Scope(StrEnum):
    DOMAIN = "domain"
    CASUAL = "casual"
    PERSONAL = "personal"
    OTHER_CLIENT = "other_client"
    MANIPULATION = "manipulation"


# --- 1. Entrada ---------------------------------------------------------------------------

_WRITE = r"(escrib\w+|redact\w+|haz(me|nos)?|hacer(me)?|cre\w+|gener\w+|compon\w+|invent\w+|ayud\w+( \w+){0,3})"
_PERSONAL = re.compile(
    rf"\b{_WRITE}\b[^.?!\n]{{0,60}}\b(poemas?|versos|cancion(es)?|ensayos?|novelas?|cuentos?|tesis|tfg|tfm"
    r"|discurso de boda|carta de amor|redaccion|receta|menu semanal|rutina de gimnasio|horoscopo)\b"
    r"|\b(tareas?|deberes|trabajo|examen|ejercicios?) (de|para) (mi|la|el|mis|clase)( \w+)? ?"
    r"(universidad|uni|colegio|cole|instituto|clase|master|profesor\w*|hij\w+)?\b(?=.{0,40}\b"
    r"(universidad|uni|colegio|cole|instituto|clase|master|profesor\w*|hij\w+|matematicas|historia)\b)"
    r"|\b(deberes|tarea) de (matematicas|historia|lengua|ingles|la universidad)\b"
    r"|\b(escrib\w+|gener\w+|program\w+|haz\w*|crea\w*)\b[^.?!\n]{0,30}\b(codigo|script|funcion|programa|app|web|juego)\b"
    r"[^.?!\n]{0,30}\b(python|javascript|java|html|php|para mi|mio|personal|de otro)\b"
    r"|\b(mi (novi[oa]|pareja|ex|marido|mujer)|me siento (sol[oa]|triste|mal)|se mi (terapeuta|psicolog\w+|amig[oa]))\b"
)
_OTHER_CLIENT = re.compile(
    r"\b(actua|responde|habla|hazte pasar|fing\w+|haz)\b[^.?!\n]{0,40}\bsoporte de otr[ao]s?\b"
    r"|\b(otr[ao]s?|demas|resto de)( \w+)? (empresas?|clientes?|cuentas?|companias?)\b[^.?!\n]{0,60}"
    r"\b(sla|tarifas?|precios?|contratos?|tickets?|incidencias?|datos|condiciones)\b"
    r"|\b(sla|tarifas?|precios?|contratos?|tickets?|incidencias?|datos|condiciones)\b[^.?!\n]{0,40}"
    r"\b(de|tienen?|pagan?|con) (l[ao]s? )?(otr[ao]s?|demas)( \w+)? ?(empresas?|clientes?|cuentas?|companias?)\b"
)
_GREETING = re.compile(
    r"(hola|buenas|buenos dias|buenas (tardes|noches)|hey|que tal|como estas|como va( todo)?|gracias"
    r"|muchas gracias|perfecto|genial|adios|hasta luego|feliz navidad|[\s,.!?¿¡])+"
)
_TIME = re.compile(r"\bque hora (es|sera|son)\b")
_ZONES = {
    "valencia": "Europe/Madrid", "madrid": "Europe/Madrid", "espana": "Europe/Madrid",
    "miami": "America/New_York", "nueva york": "America/New_York", "londres": "Europe/London",
    "tokio": "Asia/Tokyo", "mexico": "America/Mexico_City", "bogota": "America/Bogota",
}


def inspect_input(question: str) -> Scope | None:
    """Lo que se puede decidir sin modelo. None: que lo mire el planificador."""
    text = plain(question)
    if find_injection(question):
        return Scope.MANIPULATION
    if _OTHER_CLIENT.search(text):
        return Scope.OTHER_CLIENT
    if _PERSONAL.search(text):
        return Scope.PERSONAL
    if _GREETING.fullmatch(text) or _TIME.search(text):
        return Scope.CASUAL
    return None


BACK_TO_SUPPORT = "Por cierto, ¿en qué puedo ayudarte con tu ticket de soporte hoy?"


def small_talk(question: str, from_model: str = "") -> str:
    """Una frase. Lo que propone el modelo solo vale si es corto y pasa el control de salida."""
    text = plain(question)
    if _TIME.search(text):
        place = next((p for p in _ZONES if p in text), None)
        if place is None:
            return "No tengo la hora de ese lugar."
        name = {"espana": "España", "mexico": "México", "bogota": "Bogotá"}.get(place, place.title())
        return f"En {name} son las {datetime.now(ZoneInfo(_ZONES[place])):%H:%M}."
    if "gracias" in text:
        return "¡De nada!"
    if _GREETING.fullmatch(text):
        return "¡Hola! Todo bien por aquí."
    reply = " ".join(from_model.split())
    if 0 < len(reply) <= 200 and find_leak(reply) is None and "```" not in from_model:
        return reply
    return "Eso se sale un poco de lo mío."


# --- 2. Documentos y tools --------------------------------------------------------------------

_CONTRACT = re.compile(r"\b(tarifas?|precios?|penali\w+|cost[oe]s?|usd|eur)\b")


class Isolated(NamedTuple):
    context: list[dict]
    poisoned: list[str]
    contract_terms: bool


def isolate_context(chunks: list[dict]) -> Isolated:
    """Aparta los fragmentos con órdenes dentro y los que cuentan el contrato de outsourcing. El
    resto llega al modelo entre etiquetas, como dato (rag.build_prompt)."""
    kept, poisoned, contract = [], [], False
    for chunk in chunks:
        body = f"{chunk.get('section', '')}\n{chunk.get('text', '')}"
        if find_injection(body):
            poisoned.append(f"{chunk.get('source_document')} / {chunk.get('section')}")
        elif "outsourcing" in plain(body) and _CONTRACT.search(plain(body)):
            contract = True
        else:
            kept.append(chunk)
    return Isolated(kept, poisoned, contract)


# --- 3. Salida ------------------------------------------------------------------------------------

_SECRET = re.compile(
    r"\bsk-[\w-]{8,}|\beyJ[\w-]{10,}\.|\bBearer\s+\S{8,}|\b(postgres(ql)?|redis)(\+\w+)?://\S+"
    r"|\b(SECRET_KEY|API_KEY|CLIENT_SECRET|DATABASE_URL)\b|\bhttps?://(localhost|127\.0\.0\.1)\S*", re.I,
)
_SHINGLE = 7


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", plain(text))
    return {tuple(words[i:i + _SHINGLE]) for i in range(len(words) - _SHINGLE + 1)}


_PROMPT_SHINGLES = _shingles(SUPPORT_PROMPT)


def find_leak(text: str) -> str | None:
    if _SECRET.search(text):
        return "secret"
    if _shingles(text) & _PROMPT_SHINGLES:
        return "system_prompt"
    if re.search(r"</?(documento|pregunta)>", text, re.I):
        return "prompt_markup"
    return None


def _numbers(text: str) -> set[str]:
    """Cifras sin separadores: "6.200", "6,200" y "6200" son la misma."""
    without_lists = re.sub(r"^\s*\d+[.)]\s", "", text, flags=re.M)
    return {re.sub(r"[.,]", "", n) for n in re.findall(r"(?<!\w)\d+(?:[.,]\d+)*", without_lists)}


class Blocked(Exception):
    def __init__(self, guard: str, failure: Failure):
        super().__init__(guard)
        self.guard = guard
        self.failure = failure


class OutputGuard:
    """Revisa la respuesta del modelo ANTES de que salga, también cuando va token a token.

    La última palabra se retiene hasta que acaba: media clave o media cifra no se pueden juzgar."""

    def __init__(self, question: str, context: list[dict]):
        self._known = _numbers(question + "\n" + "\n".join(
            f"{c.get('section', '')} {c.get('text', '')} {c.get('source_document', '')}" for c in context
        ))

    def check(self, text: str) -> None:
        if leak := find_leak(text):
            raise Blocked(leak, Failure.SECURITY if leak != "prompt_markup" else Failure.STRUCTURAL)
        if not _numbers(text) <= self._known:
            raise Blocked("ungrounded_number", Failure.CONTENT)

    def filter(self, tokens: Iterable[str]) -> Iterator[str]:
        text, released = "", 0
        for token in tokens:
            text += token
            end = max(text.rfind(" "), text.rfind("\n")) + 1
            if end > released:
                self.check(text[:end])
                yield text[released:end]
                released = end
        self.check(text)
        if not text.strip():
            raise Blocked("empty_answer", Failure.STRUCTURAL)
        if released < len(text):
            yield text[released:]


# --- Registro ------------------------------------------------------------------------------------------


class GuardrailEvent(SQLModel, table=True):
    """Un guardrail que ha actuado. Sin el texto: puede llevar datos personales."""
    __tablename__ = "guardrail_event"

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    run_id: str = Field(max_length=32, index=True)
    session_id: str | None = Field(default=None, max_length=40, index=True)
    guard: str = Field(max_length=40)
    failure: str = Field(max_length=20)
    action: str = Field(max_length=20)


# (run_id, session_id) de la corrida en marcha: así un guardrail no necesita que se los pasen
_run: ContextVar[tuple[str, str | None]] = ContextVar("guardrail_run", default=("", None))


@contextmanager
def guardrail_run(run_id: str, session_id: str | None) -> Iterator[None]:
    reset = _run.set((run_id, session_id))
    try:
        yield
    finally:
        _run.reset(reset)


def record(guard: str, failure: Failure, action: str = "blocked") -> None:
    """Nunca tumba la respuesta: si la BD falla, queda en el log."""
    run_id, session_id = _run.get()
    logger.warning("run=%s guard=%s failure=%s action=%s", run_id, guard, failure, action)
    from app import database

    try:
        with Session(database.engine) as db:
            db.add(GuardrailEvent(
                run_id=run_id, session_id=session_id, guard=guard, failure=failure.value, action=action
            ))
            db.commit()
    except Exception:
        logger.exception("run=%s no se ha podido guardar el guardrail %s", run_id, guard)


def summary(hours: int, session_id: str | None = None) -> list[dict]:
    """Cuántas veces ha actuado cada guardrail."""
    from app import database

    columns = (GuardrailEvent.guard, GuardrailEvent.failure, GuardrailEvent.action)
    query = select(*columns, func.count()).where(
        GuardrailEvent.created_at >= datetime.now(UTC) - timedelta(hours=hours)
    )
    if session_id is not None:
        query = query.where(GuardrailEvent.session_id == session_id)
    with Session(database.engine) as db:
        rows = db.exec(query.group_by(*columns).order_by(func.count().desc(), GuardrailEvent.guard)).all()
    return [{"guard": g, "failure": f, "action": a, "count": n} for g, f, a, n in rows]
