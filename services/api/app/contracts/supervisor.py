"""El supervisor: decide a qué especialista preguntar, y junta lo que contestan.

    supervise ─┬─ (consultas nuevas) ─> prices, contracts ─> supervise
               └─ (suficiente, o límite) ─> compose

No ve el histórico ni los contratos: solo la petición, la lista de proveedores y las respuestas.
"""
import logging
import operator
import re
from typing import Annotated, Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from app import money
from app.agent.harness import _numbers, find_leak
from app.contract_models import Answer, Brief, Finding, PricedSupplier, Task
from app.contracts.catalog import MAX_CONSULTS, MAX_ROUNDS, Verdict
from app.contracts.legal import ContractSpecialist, ContractTools, spanish
from app.contracts.prices import PriceSpecialist, PriceTools
from app.services import audit
from data.pipelines.rfp_intake.llm import AgentError, ask_json

logger = logging.getLogger(__name__)
NAME = "supervisor-proveedores"
ROLE = "supervisor_proveedores"

_INSTRUCTIONS = f"""\
Coordinas a dos especialistas. Recibes la petición de Operaciones, los proveedores y lo que ya han contestado.
Decide qué falta por preguntar. No contestes tú y no hagas cuentas.
Devuelve {{"brief": id de proveedor o null, "tasks": [{{"action": ..., "supplier_id": ..., "percent": número o null, \
"situation": texto o null}}]}}. Lista vacía si ya está todo.
- "prices.history": precio actual y evolución. "prices.increase": la última subida.
- "prices.impact": cuánto cuesta al año la última subida. "prices.compare": alternativas y su precio.
- "contracts.increase": si el contrato permite una subida. "percent" solo si la petición dice cuánto.
- "contracts.deadlines": vencimiento, renovación y hasta cuándo se puede cancelar.
- "contracts.exit": salir antes de tiempo. "contracts.clause": cualquier otra cosa del contrato, en "situation".
"brief": solo si piden un resumen o informe para renegociar; entonces no hacen falta tareas.
Como máximo {MAX_CONSULTS} tareas en total. Usa solo proveedores de la lista."""


class _Plan(BaseModel):
    model_config = ConfigDict(extra="ignore")
    brief: str | None = None
    tasks: list[dict] = Field(default_factory=list, max_length=20)


class _Lead(BaseModel):
    model_config = ConfigDict(extra="ignore")
    conclusion: str = Field(max_length=600)


class Specialists:
    """Cada especialista con sus herramientas. Deja constancia de cada consulta con su nombre."""

    def __init__(self, session: Session, today=None):
        self._price_tools = PriceTools(session)
        self.prices = PriceSpecialist(self._price_tools)
        self.contracts = ContractSpecialist(ContractTools(session), today)

    def run(self, task: Task) -> Finding:
        side, action = task.action.split(".")
        if side == "prices":
            finding = getattr(self.prices, action)(task.supplier_id)
        elif action == "increase":
            finding = self._contract_increase(task)
        elif action == "clause":
            finding = self.contracts.clause(task.supplier_id, task.situation or "")
        else:
            finding = getattr(self.contracts, action)(task.supplier_id)
        agent = self.prices.name if side == "prices" else self.contracts.name
        audit.record(audit.Actor.process(agent, "contracts"), "supplier.consulted", "priced_supplier", task.supplier_id,
                     consult=task.action, verdict=finding.verdict and finding.verdict.value)
        return finding

    def _contract_increase(self, task: Task) -> Finding:
        """El de contratos no ve precios: la subida y el acumulado se los pasa el supervisor."""
        if task.percent is not None:
            return self.contracts.increase(task.supplier_id, task.percent)
        change, accumulated = self._price_tools.change(task.supplier_id), self._price_tools.accumulated(task.supplier_id)
        return self.contracts.increase(task.supplier_id, change and change[2], accumulated and accumulated.value)


class State(TypedDict, total=False):
    question: str
    round: int
    asked: list[Task]
    brief: str | None
    findings: Annotated[list[Finding], operator.add]
    text: str


def _deps(config: RunnableConfig) -> tuple[Session, Specialists]:
    return config["configurable"]["session"], config["configurable"]["specialists"]


def _valid(raw: dict, question: str, suppliers: set[str]) -> Task | None:
    try:
        task = Task.model_validate({k: raw.get(k) for k in Task.model_fields})
    except ValueError:
        return None
    if task.supplier_id not in suppliers or (task.action == "contracts.clause" and not task.situation):
        return None
    # Un porcentaje que no está en la petición se lo ha inventado
    if task.percent is not None and re.sub(r"\D", "", f"{task.percent.normalize():f}") not in _numbers(question):
        task = task.model_copy(update={"percent": None})
    return task


def supervise(state: State, config: RunnableConfig) -> State:
    session, _ = _deps(config)
    round_, asked = state.get("round", 0) + 1, state.get("asked", [])
    if round_ > MAX_ROUNDS or len(asked) >= MAX_CONSULTS:
        return {"round": round_, "asked": asked}
    suppliers = session.exec(select(PricedSupplier)).all()
    listing = "\n".join(f"{s.id} · {s.name} · {s.category} · {s.country}" for s in suppliers)
    done = "\n".join(f"- {f.action} {f.supplier_id}: {f.text}" for f in state.get("findings", [])) or "(nada todavía)"
    try:
        plan = ask_json(ROLE, _INSTRUCTIONS, f"PETICIÓN: {state['question']}\n\nPROVEEDORES:\n{listing}\n\nRESPUESTAS:\n{done}", _Plan)
    except AgentError:
        if round_ == 1:
            raise
        return {"round": round_, "asked": asked}  # con lo que ya se sabe se puede contestar
    ids = {s.id for s in suppliers}
    if round_ == 1 and plan.brief in ids:
        return {"round": round_, "asked": asked, "brief": plan.brief}
    new = []
    for raw in plan.tasks:
        task = _valid(raw, state["question"], ids)
        if task and task not in asked and task not in new and len(asked) + len(new) < MAX_CONSULTS:
            new.append(task)
    return {"round": round_, "asked": [*asked, *new]}


def dispatch(state: State) -> list[Send] | Literal["compose"]:
    pending = state["asked"][len(state.get("findings", [])):]
    if state.get("brief") or not pending:
        return "compose"
    return [Send(task.action.split(".")[0], {"task": task}) for task in pending]


def consult(state: dict, config: RunnableConfig) -> State:
    return {"findings": [_deps(config)[1].run(state["task"])]}


def compose(state: State) -> State:
    """Lo que dicen los especialistas, tal cual. Si son varios, una conclusión delante."""
    findings = state.get("findings", [])
    if state.get("brief") or not findings:
        return {"text": ""}
    body = "\n".join(f.text for f in findings)
    if len(findings) == 1:
        return {"text": body}
    try:
        lead = ask_json(
            ROLE, 'Resume en una o dos frases la conclusión para quien pregunta. No añadas datos ni recomendaciones que no estén. '
            'JSON: {"conclusion": "..."}', f"PETICIÓN: {state['question']}\n\nRESPUESTAS:\n{body}", _Lead,
        ).conclusion
    except AgentError:
        return {"text": body}
    if not _numbers(lead) <= _numbers(body) or find_leak(lead):
        return {"text": body}
    return {"text": f"{lead}\n\n{body}"}


def _build():
    builder = StateGraph(State)
    builder.add_node(supervise)
    builder.add_node("prices", consult)
    builder.add_node("contracts", consult)
    builder.add_node(compose)
    builder.add_edge(START, "supervise")
    builder.add_conditional_edges("supervise", dispatch, ["prices", "contracts", "compose"])
    builder.add_edge("prices", "supervise")
    builder.add_edge("contracts", "supervise")
    builder.add_edge("compose", END)
    return builder.compile(name="supplier_supervisor")


_GRAPH = _build()


def ask(session: Session, question: str, today=None) -> Answer:
    """AgentError si el modelo no responde."""
    specialists = Specialists(session, today)
    # Una sesión de base de datos no se comparte entre hilos: las consultas, de una en una
    state = _GRAPH.invoke({"question": question}, {"max_concurrency": 1, "configurable": {"session": session, "specialists": specialists}})
    audit.record(audit.Actor.process(NAME, "contracts"), "supplier.answered", "priced_supplier", None, consults=len(state.get("asked", [])))
    if state.get("brief"):
        brief = build_brief(session, state["brief"], today)
        return Answer(text=brief.recommendation, findings=brief.findings, brief=brief)
    text = state["text"] or "No sé a qué proveedor o a qué contrato te refieres. Dime el nombre del proveedor y qué quieres saber."
    return Answer(text=text, findings=state.get("findings", []))


# --- Sin modelo: revisar una subida y preparar el resumen --------------------------------------------


def review_increase(session: Session, supplier_id: str, today=None) -> list[Finding]:
    """Lo que se hace solo cuando sube un precio: cuánto, si el contrato lo permite y qué cuesta."""
    specialists = Specialists(session, today)
    increase = specialists.run(Task(action="prices.increase", supplier_id=supplier_id))
    change = specialists._price_tools.change(supplier_id)
    if change is None or change[2] <= 0:
        return [increase]
    return [increase, *(
        specialists.run(Task(action=action, supplier_id=supplier_id)) for action in ("contracts.increase", "prices.impact")
    )]


def build_brief(session: Session, supplier_id: str, today=None) -> Brief:
    """Resumen para renegociar: qué pagamos, qué cobran los demás y qué deja hacer el contrato."""
    specialists = Specialists(session, today)
    findings = [specialists.run(Task(action=action, supplier_id=supplier_id)) for action in (
        "prices.history", "prices.increase", "prices.impact", "prices.compare",
        "contracts.increase", "contracts.deadlines", "contracts.exit",
    )]
    by = {f.action: f for f in findings}
    audit.record(audit.Actor.process(NAME, "contracts"), "supplier.brief_created", "priced_supplier", supplier_id)
    return Brief(
        supplier_id=supplier_id, supplier_name=session.get_one(PricedSupplier, supplier_id).name,
        recommendation=_recommend(session, supplier_id, by, specialists), findings=findings,
    )


def _figure(finding: Finding, label: str):
    return next((f for f in finding.figures if f.label.startswith(label)), None)


def _recommend(session: Session, supplier_id: str, by: dict[str, Finding], specialists: Specialists) -> str:
    """Reglas, no opinión: qué pedir, con qué apoyo y hasta cuándo."""
    change = _figure(by["prices.increase"], "Variación")
    raised = change is not None and change.value > 0
    verdict, impact = by["contracts.increase"].verdict, _figure(by["prices.impact"], "Impacto anual")
    steps = []
    if raised and verdict is Verdict.NOT_ALLOWED:
        limit = _figure(by["contracts.increase"], "Subida máxima")
        target = "volver al precio anterior" if limit.value == 0 else f"no pasar del {limit.text}"
        saving = f". La subida cuesta {impact.text} al año" if impact else ""
        steps.append(f"Reclama la subida: el contrato no la permite. Pide {target}{saving}.")
    elif raised and verdict is Verdict.ALLOWED:
        steps.append("El contrato permite la subida: no se puede reclamar, solo negociar.")
    elif raised and verdict is Verdict.UNCLEAR:
        steps.append("Antes de reclamar, revisa la cláusula en el PDF: no está claro si la subida se permite.")
    elif raised:
        steps.append("Ningún contrato limita la subida: solo se puede negociar.")
    cheaper = [f for f in by["prices.compare"].figures if f.label.startswith("Diferencia anual") and f.value < 0]
    if cheaper:
        best = min(cheaper, key=lambda f: f.value)
        rival = best.label.removeprefix("Diferencia anual con ")
        steps.append(f"Usa como apoyo el precio de {rival}: serían {money.number(abs(best.value))} {best.unit} menos al año.")
    tools = specialists.contracts._tools
    contract = tools.contract(supplier_id)
    limit_day = contract and tools.cancel_before(contract.id)
    if limit_day and limit_day >= specialists.contracts._today:
        steps.append(f"Decide antes del {spanish(limit_day)}: es el último día para avisar de que no se renueva.")
    elif limit_day:
        steps.append("El plazo para no renovar ya ha pasado.")
    return " ".join(steps) or "No hay ninguna subida que reclamar ni una alternativa más barata."
