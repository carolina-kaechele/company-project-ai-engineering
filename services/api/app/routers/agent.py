"""Router del agente de soporte. Sin lógica de negocio: solo invoca el grafo.

- POST /agent/query: pregunta → respuesta. Convive con /knowledge/query.
- GET /agent/runs/{run_id}: trace de una corrida (quien la lanzó o un admin).
- GET /agent/actions: qué decidió el agente y por qué (solo admin).
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.agent import harness
from app.agent.actions import list_actions
from app.agent.runner import AgentRunError, run_agent
from app.agent.traces import load_trace
from app.access_catalog import Capability
from app.database import get_db
from app.deps import limit_llm
from app.permissions import Access, get_access, require

router = APIRouter(prefix="/agent", tags=["agent"])

UNAVAILABLE = "El agente no está disponible ahora mismo. Inténtalo de nuevo en unos minutos."


class AgentQuery(BaseModel):
    # Sin min_length: la pregunta vacía la resuelve una arista del grafo
    question: str = Field(max_length=1000)


class AgentAnswer(BaseModel):
    run_id: str
    answer: str


@router.post("/query", response_model=AgentAnswer)
def agent_query(body: AgentQuery, current_user: dict = Depends(limit_llm)) -> AgentAnswer:
    try:
        trace = run_agent(body.question, user=current_user)
    except AgentRunError as error:
        raise HTTPException(
            status_code=503, detail=f"{UNAVAILABLE} (referencia: {error.run_id})"
        ) from None
    return AgentAnswer(run_id=trace["run_id"], answer=trace["answer"])


@router.get("/runs/{run_id}")
def read_run(run_id: str, access: Access = Depends(get_access)) -> dict:
    trace = load_trace(run_id)
    allowed = trace and (
        trace["user_id"] == access.user["id"] or access.can(Capability.ALL_DEPARTMENTS)
    )
    if not allowed:
        # 404 también si es de otra persona: no se confirma que la corrida exista
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    return trace


class GuardrailCount(BaseModel):
    guard: str
    failure: harness.Failure
    action: str
    count: int


@router.get(
    "/guardrails", response_model=list[GuardrailCount],
    dependencies=[Depends(require(Capability.VIEW_AUDIT))],
)
def read_guardrails(
    hours: int = Query(default=24, ge=1, le=24 * 90),
    session_id: str | None = Query(default=None, max_length=40),
):
    """Cuántas veces ha actuado cada guardrail, en las últimas horas o en una conversación."""
    return harness.summary(hours, session_id)


class AgentActionRead(BaseModel):
    created_at: datetime
    agent_id: str
    run_id: str
    user_id: str | None
    action: str
    reason: str
    needs_review: bool


@router.get("/actions", response_model=list[AgentActionRead], dependencies=[Depends(require(Capability.ADMINISTER))])
def read_actions(
    run_id: str | None = None,
    needs_review: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db),
):
    """Las más recientes primero. `needs_review=true` es la cola de lo que revisa una persona."""
    return list_actions(session, run_id=run_id, needs_review=needs_review, limit=limit)
