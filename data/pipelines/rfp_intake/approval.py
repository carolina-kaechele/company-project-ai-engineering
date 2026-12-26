"""Parte 3 · Aprobación humana y cierre.

Dos grafos con checkpointer. Cada departamento tiene su hilo, así que su pausa no toca a los demás:

  rfp-{ticket_id}:{departamento}
    open_review ─> wait_for_human ─┬─ approve ─────────> approve ─┬─ (bloqueada) ─> open_review
                   (interrupt)     │                              └─> END
                                   ├─ request_changes ─> revise ───> open_review
                                   └─ reject ──────────> reject ───> END

  rfp-{ticket_id}
    detect_conflicts ─┬─ (hay, y quedan arbitrajes) ─> arbitrate ─> detect_conflicts
                      ├─ (todo aprobado, sin conflictos) ─> compile_document ─> END
                      └─ (falta alguien) ─> END

Los borradores están en la base de datos; en los checkpoints solo va por dónde va cada hilo.
"""
from datetime import date
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from data.pipelines.rfp_intake import evaluators
from data.pipelines.rfp_intake.conflicts import find_conflicts
from data.pipelines.rfp_intake.drafting import revise as redraft
from data.pipelines.rfp_intake.llm import AgentError
from data.pipelines.rfp_intake.runtime import runtime, traced
from data.pipelines.rfp_intake.schemas import (
    CURRENCY_BY_HQ,
    DEPARTMENTS,
    ApprovalStatus,
    Decision,
    DepartmentId,
    FinalDocument,
    SectionRecord,
    SectionStatus,
    Status,
)

# Cambios que puede pedir una persona sobre la misma sección. Después, que la corrija a mano
MAX_REVIEW_ROUNDS = 3
# Veces que el árbitro obliga a reescribir antes de dejárselo a las personas
MAX_ARBITRATIONS = 2
# BRIEFING §7: sin esto no se puede aprobar
BLOCKING_RULES = {"support-sla-24h", "currency-by-hq"}


def review_thread(ticket_id: str, department: str) -> str:
    return f"rfp-{ticket_id}:{department}"


def closing_thread(ticket_id: str) -> str:
    return f"rfp-{ticket_id}"


class ReviewState(TypedDict, total=False):
    ticket_id: str
    department_id: str
    rounds: int
    decision: dict
    # Por qué se le vuelve a preguntar
    message: str | None


def _section(state: ReviewState, config: RunnableConfig) -> SectionRecord:
    sections = runtime(config).store.load_sections(state["ticket_id"])
    return next(s for s in sections if s.department_id == state["department_id"])


# --- Un departamento ---------------------------------------------------------------------------


@traced("review_opener", "department_id", "rounds", "message")
def open_review(state: ReviewState, config: RunnableConfig) -> ReviewState:
    runtime(config).store.set_approval(
        state["ticket_id"], DepartmentId(state["department_id"]), ApprovalStatus.PENDING, message=state.get("message")
    )
    return {"rounds": state.get("rounds", 0), "message": None}


@traced("human_reviewer", "department_id", "rounds")
def wait_for_human(state: ReviewState, config: RunnableConfig) -> ReviewState:
    """La pausa. Al reanudar, lo que llega se valida antes de dejarlo entrar."""
    answer = interrupt({"ticket_id": state["ticket_id"], "department_id": state["department_id"], "rounds": state["rounds"]})
    try:
        decision = Decision.model_validate(answer)
    except ValidationError:
        return {"decision": {}, "message": "La respuesta no era válida"}
    if decision.action == "request_changes" and state["rounds"] >= MAX_REVIEW_ROUNDS:
        return {"decision": {}, "message": f"Ya se ha reescrito {MAX_REVIEW_ROUNDS} veces: corrige el texto a mano"}
    return {"decision": decision.model_dump(), "message": None}


def after_human(state: ReviewState) -> str:
    return {"approve": "approve", "request_changes": "revise", "reject": "reject"}.get(
        state["decision"].get("action"), "open_review"
    )


def _reevaluate(state: ReviewState, section: SectionRecord, config: RunnableConfig) -> SectionRecord:
    """Un texto corregido a mano cumple las mismas reglas. La pertinencia ya la ha juzgado la persona."""
    store, decision = runtime(config).store, state["decision"]
    content = decision["edited_content"]
    handoff = store.load_handoff(state["ticket_id"])
    source = next(s for s in handoff.sections if s.department_id == section.department_id)
    draft = section.draft.model_copy(update={
        "content": content, "currency": CURRENCY_BY_HQ.get(handoff.metadata.client_hq),
        "response_sla_hours": 24 if section.department_id == DepartmentId.SOPORTE else None,
        **{name: decision[name] for name in ("time_to_close_business_days", "training_start_business_day")
           if decision[name] is not None},
    })
    # Las cifras las pone una persona: se dan por conocidas
    compliance = evaluators.compliance(
        draft, source, handoff.metadata.client_hq, content, store.other_clients(state["ticket_id"])
    )
    evaluation = section.evaluation.model_copy(update={
        "compliance": compliance, "readability": evaluators.readability(draft),
        "overall_pass": compliance.passed, "feedback_for_generator": "",
    })
    return section.model_copy(update={"draft": draft, "evaluation": evaluation})


@traced("approval_recorder", "department_id", "decision")
def approve(state: ReviewState, config: RunnableConfig) -> ReviewState:
    store, decision, section = runtime(config).store, state["decision"], _section(state, config)
    if decision["edited_content"]:
        section = _reevaluate(state, section, config)
        store.save_draft(
            state["ticket_id"], section.department_id,
            SectionStatus.PASSED if section.evaluation.overall_pass else SectionStatus.NEEDS_HUMAN_REVIEW,
            0, section.draft, section.evaluation,
        )
    blocked = [v.message for v in section.evaluation.compliance.violations if v.rule_id in BLOCKING_RULES]
    if blocked:
        return {"message": f"No se puede aprobar todavía. {' '.join(blocked)}"}
    store.set_approval(
        state["ticket_id"], section.department_id, ApprovalStatus.APPROVED, decision["approver"], decision["comment"]
    )
    return {"message": None}


@traced("change_requester", "department_id", "decision", "rounds")
def revise(state: ReviewState, config: RunnableConfig) -> ReviewState:
    store, section = runtime(config).store, _section(state, config)
    try:
        redraft(
            state["ticket_id"], store.load_handoff(state["ticket_id"]), section.department_id, section.draft,
            state["decision"]["comment"], config,
        )
    except AgentError:
        # El borrador anterior sigue ahí, y este intento no cuenta
        return {"message": "El modelo no ha respondido. Vuelve a pedir el cambio o corrígelo a mano"}
    return {"rounds": state["rounds"] + 1, "message": None}


@traced("rejection_recorder", "department_id", "decision")
def reject(state: ReviewState, config: RunnableConfig) -> ReviewState:
    """La propuesta se queda parada hasta que Ventas la reabra: no se envía sin esta sección."""
    decision = state["decision"]
    runtime(config).store.set_approval(
        state["ticket_id"], DepartmentId(state["department_id"]), ApprovalStatus.REJECTED,
        decision["approver"], decision["comment"],
    )
    return {}


def build_review_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    builder = StateGraph(ReviewState)
    for node in (open_review, wait_for_human, approve, revise, reject):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "open_review")
    builder.add_edge("open_review", "wait_for_human")
    builder.add_conditional_edges("wait_for_human", after_human, ["approve", "revise", "reject", "open_review"])
    builder.add_conditional_edges("approve", lambda s: "open_review" if s["message"] else END, ["open_review", END])
    builder.add_edge("revise", "open_review")
    builder.add_edge("reject", END)
    return builder.compile(checkpointer=checkpointer, name="rfp_department_review")


# --- Todos los departamentos ---------------------------------------------------------------------------


class ClosingState(TypedDict, total=False):
    ticket_id: str
    arbitrations: int
    conflicts: list[dict]
    all_approved: bool


@traced("conflict_detector", "arbitrations")
def detect_conflicts(state: ClosingState, config: RunnableConfig) -> ClosingState:
    store = runtime(config).store
    sections = store.load_sections(state["ticket_id"])
    conflicts = find_conflicts(store.load_handoff(state["ticket_id"]), {s.department_id: s.draft for s in sections})
    store.save_conflicts(state["ticket_id"], conflicts)
    return {
        "arbitrations": state.get("arbitrations", 0),
        "conflicts": [c.model_dump(mode="json") for c in conflicts],
        "all_approved": all(s.approval_status is ApprovalStatus.APPROVED for s in sections),
    }


def after_detect(state: ClosingState) -> str:
    if state["conflicts"]:
        return "arbitrate"
    return "compile_document" if state["all_approved"] else END


@traced("arbiter", "conflicts", "arbitrations")
def arbitrate(state: ClosingState, config: RunnableConfig) -> ClosingState:
    """Aplica la regla fija de cada conflicto en nombre de su árbitro: obliga a cambiar la sección.

    Un cambio anula la aprobación que tuviera: nadie firma un texto que no ha visto. Agotado el
    límite, el conflicto se queda abierto y lo tiene que corregir a mano quien aprueba."""
    store = runtime(config).store
    handoff = store.load_handoff(state["ticket_id"])
    sections = {s.department_id: s for s in store.load_sections(state["ticket_id"])}
    exhausted = state["arbitrations"] >= MAX_ARBITRATIONS
    for conflict in state["conflicts"]:
        for name, instructions in conflict["changes"].items():
            section = sections[DepartmentId(name)]
            if not exhausted:
                redraft(state["ticket_id"], handoff, section.department_id, section.draft, instructions, config)
            if section.approval_status is ApprovalStatus.APPROVED:
                store.set_approval(
                    state["ticket_id"], section.department_id, ApprovalStatus.PENDING,
                    message=f"{conflict['arbiter']}: {conflict['message']}",
                )
    return {"arbitrations": state["arbitrations"] + 1}


@traced("document_synthesizer", "ticket_id")
def compile_document(state: ClosingState, config: RunnableConfig) -> ClosingState:
    """Junta lo aprobado tal cual. Sin modelo: nadie ha firmado otras palabras."""
    store = runtime(config).store
    handoff, sections = store.load_handoff(state["ticket_id"]), store.load_sections(state["ticket_id"])
    client = handoff.metadata.client_name or "Cliente"
    titles = {
        DepartmentId.SELECCION: "Búsqueda y selección", DepartmentId.CAPACITACION: "Formación",
        DepartmentId.SOPORTE: "Soporte al cliente",
    }
    parts = [f"# Propuesta para {client}", f"Nexova Solutions · {date.today():%d/%m/%Y}"]
    parts += [f"## {titles[s.department_id]}\n\n{s.draft.content}" for s in sections]
    final = FinalDocument(
        ticket_id=state["ticket_id"], client_name=client, currency=CURRENCY_BY_HQ.get(handoff.metadata.client_hq),
        sections=[{
            "department_id": s.department_id.value, "department_name": DEPARTMENTS[s.department_id].name,
            "approver": s.approver, "content": s.draft.content,
        } for s in sections],
        to_confirm=list(dict.fromkeys(item for s in sections for item in s.draft.to_confirm)),
        markdown="\n\n".join(parts) + "\n",
    )
    store.save_final_document(state["ticket_id"], final)
    store.set_status(state["ticket_id"], Status.TERMINADO)
    return {}


def build_closing_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    builder = StateGraph(ClosingState)
    for node in (detect_conflicts, arbitrate, compile_document):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "detect_conflicts")
    builder.add_conditional_edges("detect_conflicts", after_detect, ["arbitrate", "compile_document", END])
    builder.add_conditional_edges(
        "arbitrate", lambda s: END if s["arbitrations"] > MAX_ARBITRATIONS else "detect_conflicts",
        ["detect_conflicts", END],
    )
    builder.add_edge("compile_document", END)
    return builder.compile(checkpointer=checkpointer, name="rfp_closing")
