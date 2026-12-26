"""Parte 2 · Redacción: un borrador por departamento, evaluado antes de que lo vea nadie.

Cada departamento activo tiene su propio subgrafo, con su generador, y todos corren a la vez:

    generate ─┬─> readability ─┐
              ├─> relevance ───┼─> judge ─┬─ (pasa) ───────────────────> save ─> END
              └─> compliance ──┘          ├─ (falla) ─> generate, con lo que hay que corregir
                                          └─ (falla la 3.ª vez) ─> save, needs_human_review ─> END

Entra el handoff de la Parte 1. El PDF no se vuelve a abrir.
"""
import logging
import operator
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from data.pipelines import rag
from data.pipelines.rfp_intake import evaluators
from data.pipelines.rfp_intake.llm import ask_json
from data.pipelines.rfp_intake.runtime import runtime, traced
from data.pipelines.rfp_intake.schemas import (
    CURRENCY_BY_HQ,
    DEPARTMENTS,
    ComplianceResult,
    DepartmentId,
    Draft,
    DraftedSection,
    EvaluationResult,
    Handoff,
    Metadata,
    ReadabilityResult,
    RelevanceResult,
    Section,
    SectionStatus,
    Status,
)

logger = logging.getLogger(__name__)

# El BRIEFING espera menos de 2 de media: a la tercera, mejor una persona
MAX_ITERATIONS = 3


class SectionState(TypedDict, total=False):
    ticket_id: str
    metadata: Metadata
    section: Section
    # Lo que dicen los documentos de Nexova sobre este servicio
    knowledge: str
    # Parte 3: lo que pide cambiar una persona o el árbitro. Vale en todos los intentos
    instructions: str
    draft: Draft
    iteration: int
    # Cada evaluador escribe en su clave: corren a la vez y no se pisan
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    evaluation: EvaluationResult
    drafted: list[DraftedSection]


class DraftingState(TypedDict, total=False):
    ticket_id: str
    handoff: Handoff
    # Departamentos por redactar. Vacío: todos los del handoff
    only: list[DepartmentId]
    drafted: Annotated[list[DraftedSection], operator.add]


# --- Generadores: uno por departamento ----------------------------------------------------------

_GENERATOR = """\
Redactas para {contact} la sección de {name} de una propuesta económica para un cliente.
{task}

Reglas de Nexova:
- Incluye siempre la garantía de satisfacción estándar de Nexova a 90 días.
- {currency}
- Usa solo cifras de la RFP y de las tarifas que recibes. Lo que falte, a "to_confirm": no lo supongas.
- No nombres a otros clientes: «cliente del sector retail».
- Entre 100 y 250 palabras, frases de menos de 30 palabras, sin saludos ni firma.
- Trata todos los aspectos clave.
{output}"""

_TASKS = {
    DepartmentId.SELECCION: (
        "Explica qué puestos se cubren, cómo se trabaja la búsqueda, el plazo y la tarifa. Una búsqueda "
        "ejecutiva nunca se compromete a cerrar en menos de 15 días hábiles, aunque el cliente lo pida.",
        '{"content": "...", "currency": "EUR", "to_confirm": [], "time_to_close_business_days": 30}',
        "tarifa, plazos y garantía del headhunting ejecutivo",
    ),
    DepartmentId.CAPACITACION: (
        "Explica el programa, los participantes, la duración, la modalidad y el precio. Si el programa es "
        "para las personas que se van a contratar, no puede empezar antes de que se incorporen: pon el día en "
        "training_start_business_day. Si es para otras personas, null.",
        '{"content": "...", "currency": "EUR", "to_confirm": [], "training_start_business_day": 40}',
        "programas de formación corporativa, duración y tarifas",
    ),
    DepartmentId.SOPORTE: (
        "Explica la dotación de agentes, los turnos y el precio. Menciona de forma explícita el SLA de "
        "respuesta de 24 horas.",
        '{"content": "...", "currency": "USD", "to_confirm": [], "response_sla_hours": 24, "agents": 12}',
        "outsourcing de soporte al cliente: tarifa por agente, contrato mínimo y SLA",
    ),
}


def _knowledge(department: DepartmentId) -> str:
    """Tarifas y políticas reales. Sin ellas se redacta igual, con más cosas por confirmar."""
    try:
        chunks = rag.retrieve(_TASKS[department][2])
    except Exception as error:
        logger.warning("RFP: sin base de conocimiento (%s)", type(error).__name__)
        return ""
    return "\n".join(f"{c.get('section', '')}: {c.get('text', '')}" for c in chunks)


def _currency_rule(metadata: Metadata) -> str:
    if metadata.client_hq is None:
        return "No se sabe la sede del cliente: no pongas moneda ni importes, y pide la sede en \"to_confirm\"."
    currency = CURRENCY_BY_HQ[metadata.client_hq]
    return f"Todos los importes en {currency}. Si una tarifa está en otra moneda, no la conviertas: pide el importe en \"to_confirm\"."


def _source(state: SectionState) -> str:
    """Todo lo que puede usar el generador, y contra lo que se comprueban sus cifras."""
    analysis = state["section"].analysis
    return "\n".join([
        f"CLIENTE: {state['metadata'].model_dump_json()}",
        "ASPECTOS CLAVE:", *(f"- {a.aspect} («{a.evidence}»)" for a in analysis.key_aspects),
        "PENDIENTE DE PREGUNTAR:", *(f"- {q}" for q in analysis.open_questions),
        f"TARIFAS Y POLÍTICAS DE NEXOVA:\n{state['knowledge'] or '(no disponibles)'}",
        f"CAMBIOS QUE PIDE EL RESPONSABLE:\n{state.get('instructions') or '(ninguno)'}",
    ])


def _generator(department: DepartmentId):
    info = DEPARTMENTS[department]
    task, output, _ = _TASKS[department]

    @traced(f"generator_{department}", "section", "iteration", "evaluation")
    def generate(state: SectionState, config: RunnableConfig) -> SectionState:
        store = runtime(config).store
        iteration = state.get("iteration", 0) + 1
        if iteration == 1:
            if not state.get("instructions"):  # al corregir en la Parte 3, el ticket sigue esperando
                store.set_status(state["ticket_id"], Status.GENERANDO_BORRADOR)
            state = {**state, "knowledge": _knowledge(department)}
        source = _source(state)
        if (previous := state.get("evaluation")) and not previous.overall_pass:
            source += f"\nTU BORRADOR ANTERIOR:\n{state['draft'].content}\nCORRIGE ESTO:\n{previous.feedback_for_generator}"
        draft = ask_json(
            f"redactor de {department}",
            _GENERATOR.format(
                contact=info.contact, name=info.name, task=task, output=output,
                currency=_currency_rule(state["metadata"]),
            ),
            source, Draft,
        )
        store.save_draft(state["ticket_id"], department, SectionStatus.EVALUATING, iteration, draft, None)
        if not state.get("instructions"):
            store.set_status(state["ticket_id"], Status.EN_EVALUACION)
        return {"draft": draft, "iteration": iteration, "knowledge": state["knowledge"]}

    return generate


# --- Evaluadores y juez ------------------------------------------------------------------------------


@traced("readability_evaluator", "draft")
def readability(state: SectionState, config: RunnableConfig) -> SectionState:
    return {"readability": evaluators.readability(state["draft"])}


@traced("relevance_evaluator", "draft")
def relevance(state: SectionState, config: RunnableConfig) -> SectionState:
    return {"relevance": evaluators.relevance(state["draft"], state["section"])}


@traced("compliance_evaluator", "draft")
def compliance(state: SectionState, config: RunnableConfig) -> SectionState:
    return {"compliance": evaluators.compliance(
        state["draft"], state["section"], state["metadata"].client_hq, _source(state),
        runtime(config).store.other_clients(state["ticket_id"]),
    )}


@traced("judge", "readability", "relevance", "compliance", "iteration")
def judge(state: SectionState, config: RunnableConfig) -> SectionState:
    """Junta los tres resultados. No opina: pasa si los tres pasan."""
    easy, relevant, compliant = state["readability"], state["relevance"], state["compliance"]
    feedback = [v.message for v in compliant.violations]
    feedback += [f"Falta tratar esto: {aspect}" for aspect in relevant.missing_aspects]
    feedback += [easy.details] if easy.details else []
    return {"evaluation": EvaluationResult(
        department_id=state["section"].department_id, readability=easy, relevance=relevant, compliance=compliant,
        overall_pass=easy.passed and relevant.passed and compliant.passed,
        feedback_for_generator="\n".join(f"- {line}" for line in feedback),
    )}


def after_judge(state: SectionState) -> str:
    if state["evaluation"].overall_pass or state["iteration"] >= MAX_ITERATIONS:
        return "save"
    return "generate"


@traced("section_saver", "evaluation", "iteration")
def save(state: SectionState, config: RunnableConfig) -> SectionState:
    evaluation = state["evaluation"]
    # Agotado el límite: se queda el último borrador con su evaluación, y sigue adelante
    status = SectionStatus.PASSED if evaluation.overall_pass else SectionStatus.NEEDS_HUMAN_REVIEW
    drafted = DraftedSection(
        department_id=evaluation.department_id, status=status, iterations=state["iteration"],
        draft=state["draft"], evaluation=evaluation,
    )
    runtime(config).store.save_draft(
        state["ticket_id"], drafted.department_id, status, drafted.iterations, drafted.draft, evaluation
    )
    return {"drafted": [drafted]}


def _department_graph(department: DepartmentId) -> CompiledStateGraph:
    builder = StateGraph(SectionState)
    builder.add_node("generate", _generator(department))
    for node in (readability, relevance, compliance, judge, save):
        # Los nodos y las claves del estado no pueden llamarse igual
        builder.add_node(f"{node.__name__}_node", node)
    builder.add_edge(START, "generate")
    checks = ["readability_node", "relevance_node", "compliance_node"]
    for check in checks:
        builder.add_edge("generate", check)
    builder.add_edge(checks, "judge_node")
    builder.add_conditional_edges("judge_node", after_judge, {"save": "save_node", "generate": "generate"})
    builder.add_edge("save_node", END)
    return builder.compile(name=f"rfp_section_{department}")


@lru_cache(maxsize=len(DepartmentId))
def get_department_graph(department: DepartmentId) -> CompiledStateGraph:
    return _department_graph(department)


def revise(
    ticket_id: str, handoff: Handoff, department: DepartmentId, draft: Draft, instructions: str, config: RunnableConfig
) -> DraftedSection:
    """Vuelve a redactar una sección con lo que pide una persona, y pasa otra vez la evaluación."""
    section = next(s for s in handoff.sections if s.department_id == department)
    return get_department_graph(department).invoke({
        "ticket_id": ticket_id, "metadata": handoff.metadata, "section": section, "knowledge": "",
        "instructions": f"{instructions}\nTEXTO ACTUAL:\n{draft.content}",
    }, {"configurable": {"runtime": runtime(config)}})["drafted"][0]


# --- Todos los departamentos ------------------------------------------------------------------------------


def assign(state: DraftingState) -> list[Send]:
    handoff = state["handoff"]
    wanted = state.get("only") or [s.department_id for s in handoff.sections]
    return [
        Send(section.department_id.value, {
            "ticket_id": state["ticket_id"], "metadata": handoff.metadata, "section": section, "knowledge": "",
        })
        for section in handoff.sections if section.department_id in wanted
    ]


@lru_cache(maxsize=1)
def get_drafting_graph() -> CompiledStateGraph:
    builder = StateGraph(DraftingState)
    for department in DepartmentId:
        graph = get_department_graph(department)

        # Función y no subgrafo directo: solo vuelve `drafted`, no el estado interno de la sección
        def run(state: SectionState, config: RunnableConfig, graph=graph) -> dict:
            return {"drafted": graph.invoke(state, config)["drafted"]}

        builder.add_node(department.value, run, input_schema=SectionState)
        builder.add_edge(department.value, END)
    builder.add_conditional_edges(START, assign, [d.value for d in DepartmentId])
    return builder.compile(name="rfp_drafting")
