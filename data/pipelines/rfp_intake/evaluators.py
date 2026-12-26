"""Evaluadores de una sección. Cada uno ve la sección y lo que necesita para juzgarla, nada más.

Legibilidad y cumplimiento son código: las reglas del BRIEFING §5 se cumplen o no, y no pueden
depender de la opinión de un modelo. La pertinencia sí la juzga el modelo.
"""
import re

from pydantic import Field

from data.pipelines.rfp_intake import document
from data.pipelines.rfp_intake.llm import ask_json
from data.pipelines.rfp_intake.schemas import (
    CURRENCY_BY_HQ,
    ComplianceResult,
    Currency,
    DepartmentId,
    Draft,
    ReadabilityResult,
    RelevanceResult,
    Section,
    Violation,
    _Output,
)

# --- Legibilidad ---------------------------------------------------------------------------

MIN_EASE = 40.0
MAX_SENTENCE_WORDS = 35


def readability(draft: Draft) -> ReadabilityResult:
    metrics = document.readability(draft.content)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", draft.content) if s.strip()]
    long = [s for s in sentences if len(s.split()) > MAX_SENTENCE_WORDS]
    problems = [f"Divide esta frase de {len(s.split())} palabras: «{s[:80]}…»" for s in long[:3]]
    if (metrics["reading_ease"] or 0) < MIN_EASE:
        problems.append(f"Usa palabras y frases más cortas: la facilidad de lectura es {metrics['reading_ease']} y hace falta {MIN_EASE:.0f}")
    return ReadabilityResult(passed=not problems, score=metrics["reading_ease"], details=" ".join(problems))


# --- Pertinencia ------------------------------------------------------------------------------

RELEVANCE = """\
Compruebas si una sección de una propuesta responde a lo que pide el cliente. No juzgas el estilo.
Recibes los aspectos numerados y la sección. Devuelve los números de los que la sección no trata o \
contradice. Uno que solo es contexto, como a qué se dedica el cliente, no hace falta que aparezca.
{"missing": [1, 3]}"""


class _Missing(_Output):
    missing: list[int] = Field(max_length=20)


def relevance(draft: Draft, section: Section) -> RelevanceResult:
    aspects = [a.aspect for a in section.analysis.key_aspects]
    numbered = "\n".join(f"{n}. {aspect}" for n, aspect in enumerate(aspects, 1))
    answer = ask_json("evaluador de pertinencia", RELEVANCE, f"ASPECTOS:\n{numbered}\nSECCIÓN:\n{draft.content}", _Missing)
    missing = [aspects[n - 1] for n in sorted(set(answer.missing)) if 1 <= n <= len(aspects)]
    return RelevanceResult(passed=not missing, missing_aspects=missing)


# --- Cumplimiento (BRIEFING §5 y §2.3) ------------------------------------------------------------

MIN_CLOSE_DAYS = 15
SLA_HOURS = 24
_CURRENCY_WORDS = {
    Currency.EUR: r"€|\beur(os?)?\b", Currency.USD: r"\$|\busd\b|\bdolar(es)?\b",
}
# Cifras que ponen los propios lineamientos
_RULE_NUMBERS = {"90", "15", "24", "7"}


def _mentions(text: str, currency: Currency) -> bool:
    return re.search(_CURRENCY_WORDS[currency], text) is not None


def _guarantee(draft: Draft, **_) -> str | None:
    if not re.search(r"garantia[^.\n]{0,80}\b90 dias\b|\b90 dias\b[^.\n]{0,80}garantia", document.normalize(draft.content)):
        return "Incluye la garantía de satisfacción estándar de Nexova a 90 días"


def _currency(draft: Draft, section: Section, client_hq, **_) -> str | None:
    text = document.normalize(draft.content)
    if client_hq is None:
        if draft.currency or any(_mentions(text, c) for c in Currency):
            return "No se sabe la sede del cliente: no pongas moneda ni importes, y pídelo en to_confirm"
        return None
    right = CURRENCY_BY_HQ[client_hq]
    wrong = Currency.USD if right is Currency.EUR else Currency.EUR
    if draft.currency is not right or _mentions(text, wrong):
        return (
            f"La propuesta va en {right}: el cliente tiene la sede en {'España' if right is Currency.EUR else 'Miami'}. "
            f"Quita los importes en {wrong}. Si no hay tarifa en {right}, no la conviertas: pídela en to_confirm"
        )
    return None


def _time_to_close(draft: Draft, **_) -> str | None:
    text = document.normalize(draft.content)
    promised = [int(n) for n in re.findall(r"\b(\d+) dias (?:habiles|laborables)\b", text)]
    promised += [int(n) * 5 for n in re.findall(r"\b(?:cierre|cubr\w+|incorporacion\w*)\b[^.]{0,60}?\b(\d+) semanas?\b", text)]
    declared = draft.time_to_close_business_days
    if declared is None:
        return "Di en cuántos días hábiles se cubren los puestos y ponlo en time_to_close_business_days"
    if min([declared, *promised]) < MIN_CLOSE_DAYS:
        return f"No se puede comprometer un cierre de menos de {MIN_CLOSE_DAYS} días hábiles"
    return None


def _support_sla(draft: Draft, **_) -> str | None:
    text = document.normalize(draft.content)
    if draft.response_sla_hours != SLA_HOURS or not re.search(r"\bsla\b[^.]{0,80}\b24 ?h|\b24 ?h(oras)?\b[^.]{0,80}\bsla\b", text):
        return "Menciona de forma explícita el SLA de respuesta de 24 horas y ponlo en response_sla_hours"
    return None


def _anonymous(draft: Draft, other_clients, **_) -> str | None:
    text = f" {document.normalize(draft.content)} "
    named = [c for c in other_clients if len(c) > 3 and f" {document.normalize(c)} " in re.sub(r"[.,:]", " ", text)]
    if named:
        # Sin repetir el nombre: esto lo lee el generador, que lo podría copiar
        return "Quita el nombre de otro cliente de Nexova. Di, por ejemplo, «cliente del sector retail»"
    return None


def _invented_numbers(draft: Draft, known_text: str, **_) -> str | None:
    known = document.numbers(known_text) | _RULE_NUMBERS
    values = [int(n) for n in known if n.isdigit() and len(n) < 8]
    totals = {str(a * b) for a in values for b in values}  # 12 agentes × 1.800 al mes
    text = re.sub(r"^\s*\d+[.)]\s", "", draft.content, flags=re.M)
    invented = sorted(document.numbers(text) - known - totals)
    if invented:
        return f"Estas cifras no están en la RFP ni en las tarifas de Nexova: {', '.join(invented)}. Quítalas y pide el dato en to_confirm"
    return None


_COMMON = {
    "guarantee-90-days": _guarantee, "currency-by-hq": _currency,
    "anonymous-references": _anonymous, "no-invented-figures": _invented_numbers,
}
RULES = {
    DepartmentId.SELECCION: {**_COMMON, "executive-search-min-15-days": _time_to_close},
    DepartmentId.CAPACITACION: _COMMON,
    DepartmentId.SOPORTE: {**_COMMON, "support-sla-24h": _support_sla},
}


def compliance(draft: Draft, section: Section, client_hq, known_text: str, other_clients: list[str]) -> ComplianceResult:
    rules = RULES[section.department_id]
    found = {
        rule_id: rule(draft, section=section, client_hq=client_hq, known_text=known_text, other_clients=other_clients)
        for rule_id, rule in rules.items()
    }
    violations = [Violation(rule_id=rule_id, message=message) for rule_id, message in found.items() if message]
    return ComplianceResult(passed=not violations, rule_ids=list(rules), violations=violations)
