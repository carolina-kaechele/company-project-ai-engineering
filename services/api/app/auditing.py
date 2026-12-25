"""Dependencia para registrar acciones desde un router:

    def update(..., auditor: Auditor = Depends(get_auditor)):
        ...
        auditor.record("incident.status_changed", "incident", id, before="open", after="resolved")

El actor sale del token y el origen, de la conexión: quien llama no puede elegirlos.
"""
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Request

from app.deps import origin_of
from app.permissions import Access, get_access
from app.services import audit


@dataclass(frozen=True)
class Auditor:
    actor: audit.Actor

    def record(
        self, action: str, resource_type: str, resource_id: Any = None,
        *, department_id: str | None = None, **detail: Any,
    ) -> None:
        audit.record(
            self.actor, action, resource_type, resource_id, department_id=department_id, **detail
        )


def get_auditor(request: Request, access: Access = Depends(get_access)) -> Auditor:
    # Por el servidor MCP, la IP es la del servidor: interesa qué cliente era
    via = access.user.get("via")
    return Auditor(audit.Actor.user(access.user, f"mcp:{via}" if via else origin_of(request)))
