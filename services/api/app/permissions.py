"""Verificación de permisos. Es el único sitio donde se decide un acceso.

Cada ruta declara lo que necesita y, si el registro tiene departamento, pregunta al `Access`:

    def update(..., access: Access = Depends(require(Capability.UPDATE))):
        access.ensure_department(record["department_id"])

Primero el rol (en la dependencia, antes de ejecutar la ruta) y después el departamento.
Los dos rechazos son 403 con su motivo, nunca un 200 vacío.
"""
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException

from app.access_catalog import MIN_RANK, Capability
from app.database import departments_table, roles_table
from app.deps import get_current_user
from app.services.access import get_row

ROLE_DENIED = "Tu rol no permite esta acción"
DEPARTMENT_DENIED = "Este registro es de otro departamento"


@dataclass(frozen=True)
class Access:
    """Quién pide y con qué alcance."""
    user: dict
    role: dict
    department: dict | None

    def can(self, capability: Capability) -> bool:
        return self.role["rank"] >= MIN_RANK[capability]

    def sees(self, department_id: str | None) -> bool:
        if self.can(Capability.ALL_DEPARTMENTS):
            return True
        return self.department is not None and self.department["id"] == department_id

    def ensure_department(self, department_id: str | None) -> None:
        if not self.sees(department_id):
            raise HTTPException(status_code=403, detail=DEPARTMENT_DENIED)

    @property
    def department_id(self) -> str | None:
        return self.department["id"] if self.department else None

    @property
    def capabilities(self) -> list[Capability]:
        return [c for c in Capability if self.can(c)]


def access_of(user: dict) -> Access:
    role = get_row(roles_table, user.get("role_id"))
    # Un rol borrado o desconocido no puede dar permisos: rango 0
    return Access(
        user=user,
        role=role or {"id": None, "code": None, "name": None, "rank": 0},
        department=get_row(departments_table, user.get("department_id")),
    )


def get_access(current_user: dict = Depends(get_current_user)) -> Access:
    return access_of(current_user)


def require(capability: Capability) -> Callable[..., Access]:
    """Dependencia: 403 si el rol no alcanza."""

    def dependency(access: Access = Depends(get_access)) -> Access:
        if not access.can(capability):
            raise HTTPException(status_code=403, detail=ROLE_DENIED)
        return access

    return dependency


def require_in(department_id: str, capability: Capability) -> Callable[..., Access]:
    """Para módulos que son enteros de un departamento: rol y departamento a la vez."""

    def dependency(access: Access = Depends(require(capability))) -> Access:
        access.ensure_department(department_id)
        return access

    return dependency
