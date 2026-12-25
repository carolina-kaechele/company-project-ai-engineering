"""Router del agente de soporte. Sin lógica de negocio: solo invoca el grafo.

- POST /agent/query: pregunta → respuesta. Convive con /knowledge/query.
- GET /agent/runs/{run_id}: trace de una corrida (quien la lanzó o un admin).
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.agent.runner import AgentRunError, run_agent
from app.agent.traces import load_trace
from app.auth_models import Role
from app.deps import get_current_user

router = APIRouter(prefix="/agent", tags=["agent"])

UNAVAILABLE = "El agente no está disponible ahora mismo. Inténtalo de nuevo en unos minutos."


class AgentQuery(BaseModel):
    # Sin min_length: la pregunta vacía la resuelve una arista del grafo
    question: str = Field(max_length=1000)


class AgentAnswer(BaseModel):
    run_id: str
    answer: str


@router.post("/query", response_model=AgentAnswer)
def agent_query(body: AgentQuery, current_user: dict = Depends(get_current_user)) -> AgentAnswer:
    try:
        trace = run_agent(body.question, user_id=current_user["id"])
    except AgentRunError as error:
        raise HTTPException(
            status_code=503, detail=f"{UNAVAILABLE} (referencia: {error.run_id})"
        ) from None
    return AgentAnswer(run_id=trace["run_id"], answer=trace["answer"])


@router.get("/runs/{run_id}")
def read_run(run_id: str, current_user: dict = Depends(get_current_user)) -> dict:
    trace = load_trace(run_id)
    allowed = trace and (
        trace["user_id"] == current_user["id"] or current_user["role"] == Role.ADMIN
    )
    if not allowed:
        # 404 también si es de otra persona: no se confirma que la corrida exista
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    return trace
