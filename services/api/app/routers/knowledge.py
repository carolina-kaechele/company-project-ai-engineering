"""Router de la base de conocimiento comercial (Hito 7 — RAG). Ruta: POST /knowledge/query.

El router solo traduce HTTP ↔ pipeline: toda la recuperación y la generación viven
en ``data/pipelines/rag.py`` (``query()``), que se importa desde la raíz del monorepo.
La respuesta lleva únicamente el texto generado por el modelo: nunca chunks, scores
ni IDs de Qdrant (esos solo se registran en el log del servidor, nivel DEBUG).
"""
import logging
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.agent.guardrails import find_injection, sanitize
from app.deps import get_current_user, limit_llm

# services/api/app/routers/knowledge.py → raíz del monorepo (para importar data/)
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from data.pipelines import rag  # noqa: E402

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/knowledge",
    tags=["knowledge"],
    # Herramienta interna para SDRs y account managers: exige sesión como el resto
    dependencies=[Depends(get_current_user)],
)


class KnowledgeQuery(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class KnowledgeAnswer(BaseModel):
    answer: str


@router.post("/query", response_model=KnowledgeAnswer, dependencies=[Depends(limit_llm)])
def knowledge_query(body: KnowledgeQuery) -> KnowledgeAnswer:
    question = sanitize(body.question)
    if find_injection(body.question):
        raise HTTPException(status_code=422, detail="Escribe la pregunta sin instrucciones para el asistente")
    if len(question) < 3:
        raise HTTPException(status_code=422, detail="Escribe una pregunta de al menos 3 caracteres")
    try:
        answer = rag.query(question)
    except Exception:
        # Qdrant caído, key del gateway ausente o modelo sin respuesta
        logger.exception("Fallo en el pipeline RAG")
        raise HTTPException(
            status_code=503,
            detail="El asistente comercial no está disponible ahora mismo. Inténtalo de nuevo en unos minutos.",
        ) from None
    return KnowledgeAnswer(answer=answer)
