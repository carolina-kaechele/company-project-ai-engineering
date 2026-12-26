"""Aprobación de las secciones de una RFP por el responsable de cada departamento.

Aparte del router de RFP, que es de Ventas: aquí entra cada departamento, y solo a lo suyo.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlmodel import Session

from app.access_catalog import RFP_REVIEW_DEPARTMENTS, Capability
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.permissions import Access, require
from app.rfp_models import DecisionCreate, Department, ReviewItem
from app.services import rfp

router = APIRouter(prefix="/rfp-approvals", tags=["rfp"])

# Aprobar es de supervisor: es quien responde por su departamento
_reviewer = require(Capability.UPDATE)


@router.get("", response_model=list[ReviewItem])
def read_pending(access: Access = Depends(_reviewer), session: Session = Depends(get_db)) -> list[ReviewItem]:
    """Lo que tiene por decidir quien pregunta."""
    mine = [Department(code) for code, owner in RFP_REVIEW_DEPARTMENTS.items() if access.sees(owner)]
    return rfp.list_reviews(session, mine)


@router.post("/{ticket_id}/{department_id}", status_code=202)
def decide(
    ticket_id: str, department_id: Department, body: DecisionCreate,
    access: Access = Depends(_reviewer), auditor: Auditor = Depends(get_auditor),
) -> dict:
    """Aprueba, pide cambios o rechaza. Reanuda el flujo de ese departamento donde se paró."""
    owner = RFP_REVIEW_DEPARTMENTS[department_id.value]
    access.ensure_department(owner)
    try:
        taken = rfp.decide(ticket_id, department_id, body, access.user["email"])
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors()[0]["msg"].removeprefix("Value error, ")) from None
    if not taken:
        raise HTTPException(status_code=409, detail="Esta sección ya no está pendiente de aprobar")
    auditor.record(f"rfp_section.{body.action}", "rfp_ticket", ticket_id, department_id=owner, section=department_id.value)
    return {"ticket_id": ticket_id}
