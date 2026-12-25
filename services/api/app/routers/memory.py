"""Lo que recuerda el agente de soporte: verlo, ver quién lo decidió y olvidarlo.

No hay POST: solo se guarda desde el chat, con la confirmación de una persona.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.access_catalog import Capability
from app.agent import memory
from app.auditing import Auditor, get_auditor
from app.memory_models import MemoryKind, Outcome
from app.permissions import Access, require

router = APIRouter(prefix="/agent/memory", tags=["agent"])


class MemoryRead(BaseModel):
    id: int
    department_id: str
    kind: MemoryKind
    subject: str
    fact: str
    approved_by: str
    created_at: datetime
    last_used_at: datetime
    uses: int


class ProposalRead(BaseModel):
    id: int
    department_id: str
    user_name: str
    kind: MemoryKind
    fact: str
    saved_fact: str | None
    reason: str
    origin_message: str
    decision_message: str | None
    outcome: Outcome
    created_at: datetime
    decided_at: datetime | None


def _scope(access: Access) -> str | None:
    """None = todos los departamentos (admin)."""
    return None if access.can(Capability.ALL_DEPARTMENTS) else access.department_id or ""


@router.get("", response_model=list[MemoryRead])
def read_memories(access: Access = Depends(require(Capability.READ))):
    return memory.list_memories(_scope(access))


@router.get("/proposals", response_model=list[ProposalRead])
def read_proposals(access: Access = Depends(require(Capability.VIEW_AUDIT))):
    """Todas las propuestas, aprobadas o no. Desde supervisor."""
    return memory.list_proposals(_scope(access))


@router.delete("/{memory_id}", status_code=204)
def forget_memory(
    memory_id: int,
    access: Access = Depends(require(Capability.UPDATE)),
    auditor: Auditor = Depends(get_auditor),
) -> None:
    """Olvida un dato. Desde supervisor: así se deshace una memoria falsa. El rastro se queda."""
    found = memory.get_memory(memory_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Esa memoria no existe")
    access.ensure_department(found.department_id)
    memory.forget(memory_id)
    auditor.record("memory.forgotten", "agent_memory", memory_id, department_id=found.department_id)
