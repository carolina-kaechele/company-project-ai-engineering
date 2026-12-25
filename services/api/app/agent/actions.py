"""Registro de decisiones del agente: qué hizo en cada corrida y por qué.

Los traces (traces.py) guardan los datos de cada nodo, para depurar. Esto es la traza para
responder "¿por qué el agente hizo eso?", y no copia la pregunta ni la respuesta: pueden
llevar datos personales. Lo que necesita a una persona queda con `needs_review`.
"""
import logging
from datetime import UTC, datetime

from sqlalchemy import Column, DateTime
from sqlmodel import Field, Session, SQLModel, select

logger = logging.getLogger("nexova.agent")

AGENT_ID = "first_line_support"


class AgentAction(SQLModel, table=True):
    __tablename__ = "agent_action"

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    agent_id: str = Field(default=AGENT_ID, max_length=50)
    run_id: str = Field(max_length=32, index=True)
    user_id: str | None = Field(default=None, max_length=36)
    action: str = Field(max_length=50)
    reason: str = Field(max_length=200)
    needs_review: bool = Field(default=False, index=True)


def describe(node: str, output: dict, state: dict) -> tuple[str, str, bool] | None:
    """(acción, motivo, needs_review) de un paso del grafo. None si no decide nada."""
    if node == "refuse_injection":
        return "refused", f"intento de inyección en la pregunta: {state.get('injection') or 'lo detecta el modelo'}", True
    if node == "redirect":
        return "redirected", f"fuera de su ámbito: {state['scope']}", False
    if node == "choose_sources":
        if not output["pending"]:
            return None
        who = "el modelo" if output["decided_by"] == "model" else "las reglas"
        return "chose_sources", f"{', '.join(output['pending'])} (lo decide {who})", False
    if node == "recall_memory" and output["memories"]:
        ids = ", ".join(str(m["id"]) for m in output["memories"])
        return "recalled_memory", f"memorias: {ids}", False
    if node == "propose_memory":
        return "proposed_memory", "pregunta a la persona si lo guarda", False
    if node == "settle_memory":
        return "settled_memory", "resultado en memory_proposal", False
    if node in ("query_incidents", "query_inventory"):
        result = output["tool_result"]
        return f"called_{result['tool']}", f"resultado: {result['status']}, {result['total']} filas", False
    if node == "tool_fallback":
        return "declined_to_guess", f"la tool no dio datos: {state['tool_result']['status']}", False
    if node == "retrieve":
        if output.get("quarantined"):
            documents = ", ".join(sorted(output["quarantined"]))
            return "quarantined_document", f"instrucciones dentro de: {documents}"[:200], True
        return "retrieved", f"{len(output['context'])} fragmentos de la base de conocimiento", False
    if node == "no_information":
        return "declined_to_guess", "ningún documento supera el umbral", False
    if node == "generate":
        return "answered", "respuesta redactada por el modelo con los fragmentos recuperados", False
    return None


def record(run_id: str, user_id: str | None, action: str, reason: str, needs_review: bool) -> None:
    """Nunca tumba la respuesta: si la BD falla, la decisión queda al menos en el log."""
    from app import database

    logger.info("run=%s action=%s reason=%s", run_id, action, reason)
    try:
        with Session(database.engine) as session:
            session.add(AgentAction(
                run_id=run_id, user_id=user_id, action=action, reason=reason, needs_review=needs_review
            ))
            session.commit()
    except Exception:
        logger.exception("run=%s no se ha podido guardar la acción %s", run_id, action)


# Lo que el agente hace sobre datos de Nexova o que alguien tiene que revisar. El resto de sus
# decisiones se queda en agent_action
_AUDITED = {"called_incidents", "called_inventory", "refused", "quarantined_document"}


def audit_action(run_id: str, user_id: str | None, action: str, reason: str) -> None:
    """Deja en el registro de auditoría que lo hizo un proceso, y en nombre de quién."""
    if action not in _AUDITED:
        return
    from app.services import audit
    from app.services.users import get_user_by_id

    user = get_user_by_id(user_id) if user_id else None
    audit.record(
        audit.Actor.process(AGENT_ID, f"run:{run_id}"), f"agent.{action}", "agent_run", run_id,
        department_id=user.get("department_id") if user else None, on_behalf_of=user_id, reason=reason,
    )


def list_actions(
    session: Session, *, run_id: str | None = None, needs_review: bool | None = None, limit: int = 100
) -> list[AgentAction]:
    query = select(AgentAction).order_by(AgentAction.id.desc()).limit(limit)
    if run_id is not None:
        query = query.where(AgentAction.run_id == run_id)
    if needs_review is not None:
        query = query.where(AgentAction.needs_review == needs_review)
    return list(session.exec(query))
