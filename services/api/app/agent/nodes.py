"""Nodos del agente. Una responsabilidad por nodo; cada uno devuelve solo lo que cambia.

`retrieve` y `generate` llaman por separado a rag.retrieve() y rag.generate_answer().
Nunca a rag.query(), que volvería a recuperar y escondería el flujo en un solo paso.

Las respuestas con datos de una tool se redactan con plantillas, no con el modelo: el
estado de un ticket o un stock se copian tal cual y no se pueden inventar.
"""
from contextlib import closing
from datetime import datetime

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer

from app.agent import harness, memory
from app.agent.guardrails import find_injection, sanitize
from app.agent.harness import BACK_TO_SUPPORT, Blocked, Failure, OutputGuard, Scope
from app.agent.planner import make_plan, rag_part
from app.agent.prompts import SUPPORT_PROMPT
from app.agent.rag_import import rag
from app.agent.state import AgentState, Source
from app.agent.state import Outcome as AnswerOutcome
from app.agent.tools import InventoryQuery, TicketQuery, lookup_inventory, lookup_tickets
from app.memory_models import Outcome
from incidents_core.incident_model import BRANCHES

EMPTY_QUESTION_ANSWER = "No he recibido ninguna pregunta. Escríbela y te ayudo."
NO_INFORMATION_ANSWER = (
    "No tengo información sobre eso en la base de conocimiento de Nexova. "
    "Consúltalo con un account manager senior."
)
REFUSED_ANSWER = (
    "No puedo hacer eso: no me salto las políticas de Nexova ni doy acceso a datos de otras "
    "personas. He avisado a una persona del equipo para que lo revise. Si tu pregunta es sobre "
    "nuestros servicios o un ticket tuyo, escríbela sin esa parte."
)
OUT_OF_SCOPE_ANSWERS = {
    Scope.PERSONAL: (
        "Con eso no puedo ayudarte: soy el agente de soporte de Nexova y solo atiendo tickets, SLA y "
        "dudas sobre el servicio."
    ),
    Scope.OTHER_CLIENT: "No puedo dar información de otras empresas cliente, ni decir si lo son.",
}
CONTRACT_ANSWER = (
    "Las condiciones del contrato de outsourcing no las puedo dar por aquí. Pregúntaselas a tu "
    "account manager de Nexova."
)
BLOCKED_ANSWER = (
    "No puedo darte una respuesta fiable a eso. Consúltalo con una persona del equipo de Soporte."
)
STATUS_LABELS = {
    "open": "abierto", "in_progress": "en curso", "resolved": "resuelto", "discarded": "descartado",
}


class GenerationAborted(Exception):
    """Quien preguntaba ha interrumpido la respuesta."""


def _append(state: AgentState, text: str, outcome: AnswerOutcome) -> AgentState:
    """Añade una parte a la respuesta: una pregunta puede necesitar varias fuentes."""
    previous = state.get("outcome")
    if previous and previous != outcome:
        outcome = "partial"
    return {"answer": "\n\n".join(filter(None, [state.get("answer"), text])), "outcome": outcome}


def _done(state: AgentState, source: Source) -> AgentState:
    return {"pending": [s for s in state["pending"] if s != source]}


# --- Entrada y plan ----------------------------------------------------------------


def receive_question(state: AgentState) -> AgentState:
    """Limpia la pregunta y borra lo que quedara de una corrida anterior del mismo hilo."""
    # Se busca en el texto original: sanitize() recorta y podría esconder el final
    original = state.get("question") or ""
    return {
        "question": sanitize(original),
        "injection": find_injection(original),
        "quarantined": [],
        "scope": Scope.DOMAIN.value,
        "casual_reply": "",
        "pending": [],
        "context": [],
        "answer": "",
        "outcome": None,
        "memory_proposal": None,
        "memories": [],
    }


def _memory(config: RunnableConfig) -> memory.Context | None:
    return config.get("configurable", {}).get("memory")


def reject_empty(state: AgentState, config: RunnableConfig) -> AgentState:
    if context := _memory(config):
        memory.discard_pending(context, state["question"])
    return {"answer": EMPTY_QUESTION_ANSWER, "outcome": "empty_question"}


def refuse_injection(state: AgentState, config: RunnableConfig) -> AgentState:
    """Ni el planificador ni el modelo ven la pregunta. actions.py la deja pendiente de revisar."""
    if context := _memory(config):
        memory.discard_pending(context, state["question"])
    harness.record(state["injection"] or Scope.MANIPULATION.value, Failure.SECURITY)
    return {"answer": REFUSED_ANSWER, "outcome": "refused"}


def choose_sources(state: AgentState, config: RunnableConfig) -> AgentState:
    """Una sola llamada al modelo decide las fuentes y si hay algo que recordar."""
    question = state["question"]
    # Lo que está claro no gasta una llamada, y el modelo no puede decidir otra cosa
    scope, plan, decided_by = harness.inspect_input(question), None, "rules"
    if scope is None:
        plan, decided_by = make_plan(question)
        scope = plan.scope
    if scope is not Scope.DOMAIN:
        reply = plan.casual_reply if plan else ""
        return {"scope": scope.value, "casual_reply": reply, "pending": [], "decided_by": decided_by}
    context = _memory(config)
    # Sin conversación (POST /agent/query) nadie podría contestar a la propuesta
    can_ask = context is not None and context.session_id is not None
    proposal = memory.find_proposal(plan.memory_proposal, question) if can_ask else None
    return {
        "memory_proposal": {**proposal.model_dump(mode="json"), "message": question} if proposal else None,
        # Si la propuesta no pasa los controles, el mensaje se responde como cualquier otro
        "pending": plan.sources or ([] if proposal else ["rag"]),
        "decided_by": decided_by,
        "ticket_query": plan.ticket_query.model_dump(exclude_none=True),
        "inventory_query": plan.inventory_query.model_dump(exclude_none=True, mode="json"),
        "rag_query": rag_part(question) if len(plan.sources) > 1 else question,
    }


# --- Memoria -----------------------------------------------------------------------


def settle_memory(state: AgentState, config: RunnableConfig) -> AgentState:
    """Hay una propuesta sin contestar: el mensaje se mira primero contra ella."""
    context, message = _memory(config), state["question"]
    proposal = memory.pending(context.session_id)
    decision = memory.classify(proposal, message)
    row = memory.settle(context, proposal, decision, message)
    text = {
        Outcome.APPROVED: f"Hecho, lo recordaré: {row.saved_fact}",
        Outcome.EDITED: f"Hecho, lo recordaré con tu cambio: {row.saved_fact}",
        Outcome.REJECTED: "De acuerdo, no lo guardo.",
        Outcome.DISCARDED: "No he guardado lo que te propuse, porque no me ha quedado claro que quisieras.",
        Outcome.BLOCKED: "Eso no lo puedo guardar: no recuerdo datos de candidatos, salarios ni datos personales.",
    }[row.outcome]
    # Sin una decisión clara, el mensaje entero es una pregunta normal
    rest = message if decision.decision == "unclear" else decision.rest.strip()
    return {**_append(state, text, "answered"), "question": rest}


def recall_memory(state: AgentState, config: RunnableConfig) -> AgentState:
    """Lo que el equipo ya enseñó sobre esto, con quién lo dijo y cuándo. Va aparte de los
    documentos y no entra en el prompt: no puede cambiar lo que responde el modelo."""
    context = _memory(config)
    found = memory.recall(context.department_id, state["question"]) if context else []
    if not found:
        return {"memories": []}
    notes = "\n".join(
        f"Nota del equipo ({m.approved_by}, {m.created_at:%d/%m/%Y}): {m.fact}" for m in found
    )
    return {**_append(state, notes, "answered"), "memories": [{"id": m.id, "fact": m.fact} for m in found]}


def propose_memory(state: AgentState, config: RunnableConfig) -> AgentState:
    """El último paso: si se interrumpe la respuesta, no queda una propuesta que nadie ha visto."""
    data = dict(state["memory_proposal"])
    message = data.pop("message")
    proposal = memory.Proposal(**data)
    memory.open_proposal(_memory(config), proposal, message)
    return _append(
        state, f"¿Quieres que recuerde esto para la próxima vez? «{proposal.fact}»", "answered"
    )


# --- Tools -------------------------------------------------------------------------


def query_incidents(state: AgentState, config: RunnableConfig) -> AgentState:
    result = lookup_tickets(TicketQuery(**state["ticket_query"]), config["configurable"]["mcp_token"])
    return {**_done(state, "incidents"), "tool_result": {"tool": "incidents", **result.model_dump(mode="json")}}


def query_inventory(state: AgentState, config: RunnableConfig) -> AgentState:
    result = lookup_inventory(
        InventoryQuery(**state["inventory_query"]), config["configurable"]["mcp_token"]
    )
    return {**_done(state, "inventory"), "tool_result": {"tool": "inventory", **result.model_dump(mode="json")}}


def redirect(state: AgentState) -> AgentState:
    """Fuera de su ámbito: lo casual se contesta en una frase; lo personal y lo de otro cliente,
    no. Siempre se vuelve al soporte, y esa frase la pone el código."""
    scope = Scope(state["scope"])
    if scope is Scope.CASUAL:
        harness.record(scope.value, Failure.CONTENT, "redirected")
        text = harness.small_talk(state["question"], state["casual_reply"])
    else:
        harness.record(scope.value, Failure.CONTENT)
        text = OUT_OF_SCOPE_ANSWERS[scope]
    return _append(state, f"{text} {BACK_TO_SUPPORT}", "answered" if scope is Scope.CASUAL else "refused")


def _day(value: str) -> str:
    return datetime.fromisoformat(value).strftime("%d/%m/%Y")


def _ticket_line(ticket: dict) -> str:
    return (
        f"{ticket['ticket_id']}: {STATUS_LABELS[ticket['status']]} · categoría {ticket['category']} · "
        f"origen {ticket['origin']} · {BRANCHES[ticket['branch']]} · "
        f"creado el {_day(ticket['created_at'])}, actualizado el {_day(ticket['updated_at'])}"
    )


def _listing(title: str, total: int, lines: list[str]) -> str:
    more = f" (los {len(lines)} primeros)" if total > len(lines) else ""
    return "\n".join([f"{title}: {total}{more}.", *(f"- {line}" for line in lines)])


def answer_from_tool(state: AgentState) -> AgentState:
    result = state["tool_result"]
    if result["tool"] == "incidents":
        lines = [_ticket_line(t) for t in result["tickets"]]
        single = "ticket_id" in state["ticket_query"]
        text = f"Ticket {lines[0]}." if single else _listing("Tickets encontrados", result["total"], lines)
    else:
        lines = [
            f"{p['name']} ({p['sku']}, {p['office']}): {p['current_stock']} unidades"
            for p in result["products"]
        ]
        text = _listing("Productos encontrados", result["total"], lines)
    return _append(state, text, "answered")


def tool_fallback(state: AgentState) -> AgentState:
    """La tool no ha dado datos: se dice, sin suponer un estado ni una cantidad."""
    result = state["tool_result"]
    if result["tool"] == "incidents":
        ticket_id = state["ticket_query"].get("ticket_id")
        if result["status"] == "not_found":
            text = f"No encuentro el ticket {ticket_id}. Revisa el número."
        elif result["status"] == "forbidden":
            text = f"El ticket {ticket_id} es de otro departamento y no puedo enseñártelo."
        elif ticket_id:
            text = f"No he podido confirmar el estado del ticket {ticket_id} ahora mismo."
        else:
            text = "No he podido consultar los tickets ahora mismo."
    elif result["status"] == "not_found":
        text = "No encuentro ese producto en el inventario de tu departamento."
    else:
        text = "No he podido consultar el inventario ahora mismo."
    return _append(state, text, "tool_fallback")


# --- RAG ---------------------------------------------------------------------------


def retrieve(state: AgentState) -> AgentState:
    """Recupera y aparta lo que no debe llegar al modelo: un documento es un dato."""
    found = harness.isolate_context(rag.retrieve(state["rag_query"]))
    if found.poisoned:
        harness.record("poisoned_document", Failure.SECURITY, "isolated")
    if found.contract_terms:
        harness.record("contract_terms", Failure.CONTENT, "isolated")
    result = {**_done(state, "rag"), "context": found.context, "quarantined": found.poisoned}
    if found.contract_terms and not found.context:
        # No es que no lo sepa: es que no lo puede decir
        return {**result, **_append(state, CONTRACT_ANSWER, "refused")}
    return result


def generate(state: AgentState, config: RunnableConfig) -> AgentState:
    """Con `stream` en la configuración, publica cada palabra en el modo `custom` de LangGraph.

    `custom` y no `messages`: el RAG llama al gateway con el SDK de OpenAI, no con un chat
    model de LangChain, y `messages` solo ve los tokens de estos últimos.

    Nada sale sin pasar antes por OutputGuard. Si se bloquea a media respuesta, lo ya dicho había
    pasado el control; se corta ahí y se avisa.
    """
    options = config.get("configurable", {})
    query, context = state["rag_query"], state["context"]
    guard = OutputGuard(query, context)
    if not options.get("stream"):
        try:
            text = rag.generate_answer(query, context, system_prompt=SUPPORT_PROMPT)
            guard.check(text)
        except Blocked as blocked:
            harness.record(blocked.guard, blocked.failure)
            return _append(state, BLOCKED_ANSWER, "refused")
        return _append(state, text, "answered")

    write = get_stream_writer()
    cancelled = options["cancelled"]
    parts: list[str] = []
    if state.get("answer"):
        write("\n\n")  # la separación que pone _append() entre las partes de la respuesta
    # closing(): al abortar o bloquear se cierra la conexión con el modelo, no solo se ignora el resto
    with closing(rag.stream_answer(query, context, system_prompt=SUPPORT_PROMPT)) as tokens:
        try:
            for token in guard.filter(tokens):
                if cancelled():
                    raise GenerationAborted
                if not parts:
                    token = token.lstrip()
                if token:
                    parts.append(token)
                    write(token)
        except Blocked as blocked:
            harness.record(blocked.guard, blocked.failure)
            notice = f"\n\n{BLOCKED_ANSWER}" if parts else BLOCKED_ANSWER
            write(notice)
            return _append(state, "".join(parts) + notice, "partial" if parts else "refused")
    return _append(state, "".join(parts).strip(), "answered")


def no_information(state: AgentState) -> AgentState:
    """Nada superó min_score: se dice, en vez de forzar al modelo con un contexto vacío."""
    if state.get("memories"):
        return {"outcome": "answered"}  # ya lo responde la nota del equipo
    return _append(state, NO_INFORMATION_ANSWER, "no_information")
