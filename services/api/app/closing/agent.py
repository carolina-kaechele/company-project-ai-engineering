"""El agente del cierre: calcula, investiga cada desviación relevante y monta el informe.

    calculate ─> investigate (una vez por desviación) ─> assemble

El modelo elige qué herramienta usar para cada desviación y redacta la hipótesis. No calcula: una cifra
que no esté en lo que le han devuelto las herramientas invalida su texto.
"""
import logging
import operator
import re
from typing import Annotated, Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, ConfigDict, Field

from app import money
from app.agent.harness import _numbers, find_leak
from app.agent.tools import plain
from app.closing import calc
from app.closing.catalog import BY_KEY, INCOME, MAX_STEPS, month_name
from app.closing_models import Explanation, LineResult, Report
from app.sensitive import find_sensitive
from data.pipelines.rfp_intake.llm import AgentError, ask_json

logger = logging.getLogger(__name__)
NAME = "agente-cierre"
ROLE = "agente_cierre"

_INSTRUCTIONS = """\
Explicas por qué una partida del cierre mensual se ha desviado del presupuesto. Trabajas por pasos.
Herramientas:
- "operations": indicadores operativos de la línea (cantidad y precio). Para ingresos.
- "unit_prices": precio y cantidad facturados por un proveedor. Para gastos de proveedor.
- "entries_by_size": los registros más grandes de la partida.
Para usar una: {"tool": "operations"}.
Cuando ya tengas datos: {"hypothesis": "..."}, una o dos frases que empiecen por "Probablemente" o "Los datos \
apuntan a", con las cifras que la sostienen tal y como te las han dado. No calcules ninguna.
Si los datos no lo explican: {"hypothesis": null}. Es una respuesta correcta.
Si hay COMENTARIOS de quien revisa, tenlos en cuenta para redactar. No nombres nunca a un cliente."""


class _Step(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tool: Literal["operations", "unit_prices", "entries_by_size"] | None = None
    hypothesis: str | None = Field(default=None, max_length=800)


class State(TypedDict, total=False):
    month: str
    comments: str
    lines: list[LineResult]
    explanations: Annotated[list[Explanation], operator.add]
    report: Report


def _ledger(config: RunnableConfig) -> calc.Ledger:
    return config["configurable"]["ledger"]


def calculate(state: State, config: RunnableConfig) -> State:
    return {"lines": calc.line_results(_ledger(config))}


def each_deviation(state: State) -> list[Send] | Literal["assemble"]:
    relevant = [line for line in state["lines"] if line.relevant]
    return [Send("investigate", {"line": line, "comments": state["comments"]}) for line in relevant] or "assemble"


def _describe(line: LineResult) -> str:
    return (
        f"{line.name} ({line.country}), {'ingreso' if line.is_income else 'gasto'}. "
        f"Presupuesto {calc.amount_text(line.budget, line.currency)}, real {calc.amount_text(line.actual, line.currency)}, "
        f"desviación {calc.amount_text(line.deviation, line.currency)} ({money.percent(line.deviation_percent, sign=True)})."
    )


def _names_client(text: str, clients: set[str]) -> bool:
    flat = plain(text)
    return any(re.search(rf"\b{re.escape(form)}\b", flat) for name in clients for form in {plain(name), plain(name).split()[-1]})


def investigate(state: dict, config: RunnableConfig) -> State:
    line, clients = state["line"], config["configurable"]["clients"]
    facts, evidence, used, hypothesis, named = _describe(line), [], [], None, False
    # El comentario de quien revisa puede nombrar a un cliente: ese trozo no llega al modelo
    comments = state["comments"]
    if comments and (_names_client(comments, clients) or find_sensitive(comments)):
        named = _names_client(comments, clients)
        comments = " ".join(
            s for s in re.split(r"(?<=[.!?])\s+|\n", comments) if not _names_client(s, clients) and not find_sensitive(s)
        )
    for _ in range(MAX_STEPS):
        shown = "\n".join(f"- {e.label}: {e.text}" for e in evidence) or "(todavía nada)"
        try:
            step = ask_json(ROLE, _INSTRUCTIONS, f"DESVIACIÓN: {facts}\nDATOS:\n{shown}\nYA USADAS: {', '.join(used) or 'ninguna'}\n"
                                                 f"COMENTARIOS: {comments or '(ninguno)'}", _Step)
        except AgentError:
            logger.warning("El modelo no ha podido explicar una desviación")
            break
        if step.tool and step.tool not in used:
            used.append(step.tool)
            evidence += calc.use_tool(_ledger(config), step.tool, line.key)
            continue
        hypothesis = step.hypothesis
        break
    if hypothesis:
        # Aun así, se comprueba lo que sale
        if _names_client(hypothesis, clients):
            hypothesis, named = None, True
        elif not evidence or not _numbers(hypothesis) <= _numbers(facts + str([e.text for e in evidence])) or find_leak(hypothesis):
            hypothesis = None
    return {"explanations": [Explanation(key=line.key, hypothesis=hypothesis, evidence=evidence, client_involved=named)]}


def assemble(state: State, config: RunnableConfig) -> State:
    lines, order = state["lines"], [line.key for line in state["lines"]]
    explanations = sorted(state.get("explanations", []), key=lambda e: order.index(e.key))
    result = calc.totals(lines)
    missing = _missing(lines, _ledger(config))
    return {"report": Report(
        month=state["month"], lines=lines, totals=result, explanations=explanations, missing=missing,
        summary=_summary(state["month"], lines, result, missing),
    )}


def _missing(lines: list[LineResult], ledger: calc.Ledger) -> list[str]:
    out = []
    for line in lines:
        where = f"{line.name} ({line.country})"
        if line.actual is None:
            out.append(f"{where}: no hay registros válidos. Tenía {calc.amount_text(line.budget, line.currency)} de presupuesto. No se cuenta como cero.")
    for entry in ledger.entries():
        if entry.doubt:
            line = BY_KEY.get(entry.line or "")
            out.append(f"Registro {entry.entry_id} ({entry.source}){f', de {line.name} ({line.country})' if line else ''}: {entry.doubt}. No está sumado.")
    for line in BY_KEY.values():
        if line.category == INCOME and line.drivers:
            found = ledger.metrics(line.business_line)
            if any(f"{m}_{side}" not in found for m in line.drivers for side in ("presupuesto", "real")):
                out.append(f"{line.name}: faltan indicadores operativos.")
    return out


def _eur(amount) -> str:
    return calc.amount_text(amount, "EUR")


def _summary(month: str, lines: list[LineResult], t, missing: list[str]) -> list[str]:
    """Cinco líneas como máximo. Solo cifras del informe."""
    relevant = [line for line in lines if line.relevant]
    out = [
        f"El resultado de {month_name(month)} es de {_eur(t.result_actual)}, frente a {_eur(t.result_budget)} de presupuesto.",
        f"Los ingresos suman {_eur(t.income_actual)}, frente a {_eur(t.income_budget)}.",
        f"Los gastos suman {_eur(t.expense_actual)}, frente a {_eur(t.expense_budget)}.",
    ]
    if relevant:
        names = ", ".join(f"{line.name} ({money.percent(line.deviation_percent, sign=True)})" for line in relevant)
        out.append(f"Desviaciones relevantes: {names}.")
    else:
        out.append("No hay desviaciones relevantes.")
    if missing:
        out.append(f"Faltan datos o hay dudas en {len(missing)} {'punto' if len(missing) == 1 else 'puntos'}: el resultado puede cambiar.")
    return out


def _build():
    builder = StateGraph(State)
    for node in (calculate, investigate, assemble):
        builder.add_node(node)
    builder.add_edge(START, "calculate")
    builder.add_conditional_edges("calculate", each_deviation, ["investigate", "assemble"])
    builder.add_edge("investigate", "assemble")
    builder.add_edge("assemble", END)
    return builder.compile(name="financial_close")


_GRAPH = _build()


def run(ledger: calc.Ledger, clients: set[str], comments: str = "") -> Report:
    # Una conexión de base de datos: las desviaciones, de una en una
    return _GRAPH.invoke(
        {"month": ledger.month, "comments": comments},
        {"max_concurrency": 1, "configurable": {"ledger": ledger, "clients": clients}},
    )["report"]
