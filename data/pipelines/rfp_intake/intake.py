"""Parte 1 · Recepción: ¿es una RFP? ¿Qué le toca a cada departamento?

    convert ─> classify ─┬─ (no es una RFP) ─> discard ──> END
                         └─ (lo es) ─> extract_metadata ─> orchestrate ─┬─> worker (seleccion) ───┐
                                                                        ├─> worker (capacitacion) ┼─> synthesize ─> END
                                                                        └─> worker (soporte) ─────┘

Solo hay un worker por departamento que hace falta, y corren a la vez.
"""
import operator
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from data.pipelines.rfp_intake import document
from data.pipelines.rfp_intake.llm import AgentError, ask_json
from data.pipelines.rfp_intake.runtime import runtime, traced
from data.pipelines.rfp_intake.schemas import (
    DEPARTMENTS,
    Classification,
    DepartmentAnalysis,
    DepartmentId,
    Handoff,
    Metadata,
    Section,
    Status,
    Subtask,
    Summary,
    WorkPlan,
)


class IntakeState(TypedDict, total=False):
    ticket_id: str
    pdf: bytes
    markdown: str
    classification: Classification
    metadata: Metadata
    subtasks: list[Subtask]
    not_covered: list[str]
    # Cada worker añade la suya: dos a la vez no se pisan
    sections: Annotated[list[Section], operator.add]
    handoff: Handoff


class WorkerState(TypedDict):
    """Lo que ve un worker: los metadatos y sus extractos. Nunca el documento entero."""
    ticket_id: str
    metadata: Metadata
    subtask: Subtask


@traced("converter", "pdf")
def convert(state: IntakeState, config: RunnableConfig) -> IntakeState:
    markdown = document.pdf_to_markdown(state["pdf"])
    tools = runtime(config)
    tools.store.save_document(
        state["ticket_id"], document.readability(markdown), tools.find_injection(markdown) is not None
    )
    return {"markdown": markdown, "pdf": b""}


CLASSIFIER = """\
Decides si el documento es una RFP para Nexova: un cliente potencial que pide una propuesta de \
búsqueda y selección, de formación corporativa o de soporte al cliente externalizado.
- Vale cualquier formato: un pliego formal o un correo informal.
- NO lo es si quien escribe quiere vender algo a Nexova, busca empleo, o pide otra cosa.
- En la duda, es una RFP: descartar a un cliente es peor que revisar un documento de más.
{"is_rfp": true, "reason": "una frase"}"""


@traced("classifier", "markdown")
def classify(state: IntakeState, config: RunnableConfig) -> IntakeState:
    return {"classification": ask_json("clasificador", CLASSIFIER, state["markdown"], Classification)}


def after_classify(state: IntakeState) -> str:
    return "extract_metadata" if state["classification"].is_rfp else "discard"


@traced("discard", "classification")
def discard(state: IntakeState, config: RunnableConfig) -> IntakeState:
    runtime(config).store.set_status(state["ticket_id"], Status.DESCARTADO, state["classification"].reason)
    return {}


METADATA = """\
Extraes los datos de la RFP. Lo que no esté, null: no lo deduzcas.
- client_name: la empresa que pide la propuesta.
- client_hq: "Spain" si su sede está en España; "Miami" si está en Miami o Estados Unidos; si no, null.
- services_requested: solo los que pide de verdad. "seleccion" (búsqueda de personas para su plantilla), \
"capacitacion" (formación) y "soporte" (un equipo de atención al cliente externalizado). Pedir un equipo \
de soporte externalizado no es pedir también selección.
- scope: qué pide y en qué cantidad, en una o dos frases.
- deadline: fecha límite que da el cliente, AAAA-MM-DD.
- budget_range: el presupuesto que menciona, tal cual.
{"client_name": null, "client_hq": null, "services_requested": [], "scope": null, "deadline": null, "budget_range": null}"""


@traced("metadata_extractor", "markdown")
def extract_metadata(state: IntakeState, config: RunnableConfig) -> IntakeState:
    text = state["markdown"]
    found = ask_json("extractor de metadatos", METADATA, text, Metadata)
    known = document.numbers(text)
    # Lo que el documento no respalda se queda vacío
    if found.client_name and not document.is_quoted(found.client_name, text):
        found.client_name = None
    if found.deadline and str(found.deadline.day) not in {n.lstrip("0") for n in known}:
        found.deadline = None
    if found.budget_range and not document.numbers(found.budget_range) <= known:
        found.budget_range = None
    if found.scope and not document.numbers(found.scope) <= known:
        found.scope = None
    found.services_requested = list(dict.fromkeys(found.services_requested))
    runtime(config).store.save_metadata(state["ticket_id"], found)
    return {"metadata": found}


ORCHESTRATOR = """\
Repartes la RFP entre los departamentos de Nexova que tienen que responder. No la respondes.
Departamentos: {departments}
- Solo los que hacen falta según lo que pide el cliente. Nunca todos por defecto.
- "excerpts": las frases del documento que necesita cada uno, copiadas literalmente. Una frase puede ir a varios.
- "not_covered": lo que pide el cliente y no hace ninguno.
{{"subtasks": [{{"department_id": "seleccion", "excerpts": ["..."]}}], "not_covered": []}}""".format(
    departments="; ".join(f'"{key}": {info.contributes}' for key, info in DEPARTMENTS.items())
)


@traced("orchestrator", "metadata", "markdown")
def orchestrate(state: IntakeState, config: RunnableConfig) -> IntakeState:
    text = state["markdown"]
    plan = ask_json("orquestador", ORCHESTRATOR, text, WorkPlan)
    subtasks = {}
    for task in plan.subtasks:
        quoted = [e for e in task.excerpts if document.is_quoted(e, text)]
        # Sin una cita válida, mejor que el departamento lea el documento a que trabaje sobre algo inventado
        subtasks[task.department_id] = Subtask(
            department_id=task.department_id, excerpts=quoted or [p[:600] for p in text.split("\n\n")][:10]
        )
    if not subtasks:
        raise AgentError("orquestador: ningún departamento para una RFP aceptada")
    return {"subtasks": list(subtasks.values()), "not_covered": plan.not_covered}


def assign_workers(state: IntakeState) -> list[Send]:
    return [
        Send("worker", {"ticket_id": state["ticket_id"], "metadata": state["metadata"], "subtask": task})
        for task in state["subtasks"]
    ]


WORKER = """\
Preparas para {contact}, responsable de {name}, lo que tiene que saber de esta RFP para su parte de la \
propuesta: {contributes}. Solo ves los extractos que le tocan.
- "key_aspects": cada dato relevante, con "evidence" copiada literalmente de los extractos.
- "requests": qué tiene que preparar o confirmar {contact}.
- "open_questions": lo que hace falta y la RFP no dice, como pregunta para el cliente. No lo supongas.
{{"key_aspects": [{{"aspect": "...", "evidence": "..."}}], "requests": ["..."], "open_questions": ["..."]}}"""


@traced("department_worker", "subtask", "metadata")
def worker(state: WorkerState, config: RunnableConfig) -> dict:
    department = state["subtask"].department_id
    info = DEPARTMENTS[department]
    metadata = state["metadata"]
    extracts = "\n".join(f"- {e}" for e in state["subtask"].excerpts)
    source = f"{metadata.model_dump_json()}\n{extracts}"
    analysis = ask_json(
        f"analista de {department}", WORKER.format(**info.model_dump()),
        f"DATOS: {metadata.model_dump_json()}\nEXTRACTOS:\n{extracts}", DepartmentAnalysis,
    )
    known = document.numbers(source)
    grounded = [
        a for a in analysis.key_aspects
        if document.is_quoted(a.evidence, extracts) and document.numbers(a.aspect) <= known
    ]
    # Una petición con una cifra que no está en la RFP compromete algo que nadie ha pedido
    requests = [r for r in analysis.requests if document.numbers(r) <= known]
    analysis = analysis.model_copy(update={"key_aspects": grounded, "requests": requests})
    if not grounded:
        analysis.open_questions.append("El análisis no ha encontrado datos claros: hay que revisar la RFP")
    section = Section(department_id=department, contact=info.contact, analysis=analysis)
    runtime(config).store.save_section(state["ticket_id"], section)
    return {"sections": [section]}


SYNTHESIZER = """\
Escribes para el equipo de Ventas un resumen de 2 a 4 frases: qué pide el cliente, qué departamentos \
participan y a quién pedir qué. Quien lo lea no abrirá la RFP. No añadas nada que no esté en el análisis.
{"summary": "..."}"""


def _plain_summary(metadata: Metadata, sections: list[Section]) -> str:
    """El mismo contenido con una plantilla, si el modelo falla o añade cifras."""
    who = "; ".join(
        f"{s.contact} ({DEPARTMENTS[s.department_id].name}): {DEPARTMENTS[s.department_id].contributes}"
        for s in sections
    )
    return f"{metadata.client_name or 'El cliente'} pide una propuesta. {metadata.scope or ''} Hay que pedir a {who}.".replace("  ", " ")


@traced("synthesizer", "metadata", "sections", "not_covered")
def synthesize(state: IntakeState, config: RunnableConfig) -> IntakeState:
    order = list(DepartmentId)
    sections = sorted(state["sections"], key=lambda s: order.index(s.department_id))
    metadata = state["metadata"]
    analysis = "\n".join([metadata.model_dump_json(), *(s.model_dump_json() for s in sections)])
    try:
        summary = ask_json("sintetizador", SYNTHESIZER, analysis, Summary).summary
        if not document.numbers(summary) <= document.numbers(analysis):
            summary = _plain_summary(metadata, sections)
    except AgentError:
        summary = _plain_summary(metadata, sections)

    questions = [q for s in sections for q in s.analysis.open_questions]
    if metadata.client_hq is None:
        questions.append("¿Dónde tiene la sede el cliente? De eso depende la moneda de la propuesta")
    questions += [f"El cliente también pide «{item}», que no cubre ningún departamento" for item in state["not_covered"]]
    handoff = Handoff(
        ticket_id=state["ticket_id"], metadata=metadata, summary=summary, sections=sections,
        open_questions=list(dict.fromkeys(questions)),
    )
    store = runtime(config).store
    store.save_handoff(state["ticket_id"], handoff)
    store.set_status(state["ticket_id"], Status.ANALISIS_COMPLETO)
    return {"handoff": handoff}


@lru_cache(maxsize=1)
def get_intake_graph() -> CompiledStateGraph:
    builder = StateGraph(IntakeState)
    for node in (convert, classify, discard, extract_metadata, orchestrate, synthesize):
        builder.add_node(node.__name__, node)
    builder.add_node("worker", worker, input_schema=WorkerState)
    builder.add_edge(START, "convert")
    builder.add_edge("convert", "classify")
    builder.add_conditional_edges("classify", after_classify, ["extract_metadata", "discard"])
    builder.add_edge("extract_metadata", "orchestrate")
    builder.add_conditional_edges("orchestrate", assign_workers, ["worker"])
    builder.add_edge("worker", "synthesize")
    builder.add_edge("synthesize", END)
    builder.add_edge("discard", END)
    return builder.compile(name="rfp_intake")
