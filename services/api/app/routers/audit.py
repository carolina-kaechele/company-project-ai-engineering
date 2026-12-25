"""Visor del registro de auditoría y captura de los accesos a candidatos."""
import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlmodel import Session

from app.access_catalog import CANDIDATES_DEPARTMENT, Capability
from app.audit_models import ActorType, AuditEntry
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.permissions import Access, require, require_in
from app.services import audit

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditRead(BaseModel):
    id: int
    created_at: datetime
    actor_type: ActorType
    actor_id: str
    actor_name: str
    action: str
    resource_type: str
    resource_id: str | None
    department_id: str | None
    origin: str
    detail: dict

    @classmethod
    def of(cls, entry: AuditEntry) -> "AuditRead":
        return cls(**{**entry.model_dump(exclude={"prev_hash", "hash"}), "detail": json.loads(entry.detail)})


class AuditPage(BaseModel):
    items: list[AuditRead]
    # Se envía como before_id para pedir la página siguiente. None: no hay más
    next_before_id: int | None


@router.get("", response_model=AuditPage)
def read_audit_log(
    actor: Annotated[str | None, Query(max_length=320, description="Email o id")] = None,
    actor_type: ActorType | None = None,
    action: Annotated[str | None, Query(max_length=60)] = None,
    resource_type: Annotated[str | None, Query(max_length=40)] = None,
    resource_id: Annotated[str | None, Query(max_length=100)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.VIEW_AUDIT)),
) -> AuditPage:
    """Admin: todo. Supervisor: su departamento. Empleado: 403."""
    entries = audit.search(
        session, department_id=access.department_id, all_departments=access.can(Capability.ALL_DEPARTMENTS),
        actor=actor, actor_type=actor_type, action=action, resource_type=resource_type,
        resource_id=resource_id, since=since, until=until, before_id=before_id, limit=limit + 1,
    )
    page = entries[:limit]
    more = len(entries) > limit
    return AuditPage(items=[AuditRead.of(e) for e in page], next_before_id=page[-1].id if more else None)


@router.get("/verify", dependencies=[Depends(require(Capability.ADMINISTER))])
def verify(session: Session = Depends(get_db)) -> dict:
    """¿Alguien ha tocado el registro? Recalcula la cadena de hashes."""
    return audit.verify_chain(session)


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CandidateEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "candidate.profile_viewed", "candidate.profile_exported", "candidate.status_changed",
        "candidate.reassigned", "vacancy.created", "vacancy.updated",
    ]
    resource_id: ShortText
    # Solo para un cambio de estado o una reasignación
    before: ShortText | None = None
    after: ShortText | None = None


@router.post("/candidate-events", status_code=204,
             dependencies=[Depends(require_in(CANDIDATES_DEPARTMENT, Capability.READ))])
def record_candidate_event(event: CandidateEvent, auditor: Auditor = Depends(get_auditor)) -> None:
    """Los candidatos viven en la API externa del tracker, así que esta API no ve esos accesos:
    el tracker los notifica aquí. Quién y desde dónde salen del token y de la conexión, nunca
    del cuerpo."""
    auditor.record(
        event.action, event.action.split(".")[0], event.resource_id, department_id=CANDIDATES_DEPARTMENT,
        **event.model_dump(include={"before", "after"}, exclude_none=True),
    )
