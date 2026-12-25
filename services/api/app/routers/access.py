"""Administración de roles y departamentos. Solo admin."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.access_catalog import Capability
from app.database import departments_table, roles_table
from app.permissions import require
from app.services.access import DuplicateCodeError, create_row, get_row, list_rows, update_row

router = APIRouter(tags=["access"], dependencies=[Depends(require(Capability.ADMINISTER))])

Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,49}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DepartmentUpdate(_Input):
    """El código no se cambia: es el que usan el código y los datos."""
    name: Name


class DepartmentCreate(DepartmentUpdate):
    code: Code


class DepartmentRead(DepartmentCreate):
    model_config = ConfigDict(extra="ignore")
    id: str


class RoleCreate(DepartmentCreate):
    """`rank` da las capacidades: 1 empleado, 2 supervisor, 3 admin."""
    rank: int = Field(ge=1, le=3)


class RoleRead(RoleCreate):
    model_config = ConfigDict(extra="ignore")
    id: str


def _create(table, data: BaseModel) -> dict:
    try:
        return create_row(table, data.model_dump())
    except DuplicateCodeError:
        raise HTTPException(status_code=409, detail="Ya existe ese código") from None


def _or_404(row: dict | None) -> dict:
    if row is None:
        raise HTTPException(status_code=404, detail="No encontrado")
    return row


@router.get("/roles", response_model=list[RoleRead])
def list_roles():
    return list_rows(roles_table)


@router.post("/roles", response_model=RoleRead, status_code=201)
def create_role(data: RoleCreate):
    return _create(roles_table, data)


@router.get("/roles/{row_id}", response_model=RoleRead)
def get_role(row_id: str):
    return _or_404(get_row(roles_table, row_id))


@router.put("/roles/{row_id}", response_model=RoleRead)
def update_role(row_id: str, data: DepartmentUpdate):
    """Solo el nombre. Cambiar el rango cambiaría de golpe los permisos de todos los que lo
    tienen, y podría dejar el sistema sin ningún admin: para eso se crea otro rol."""
    return _or_404(update_row(roles_table, row_id, data.model_dump()))


@router.get("/departments", response_model=list[DepartmentRead])
def list_departments():
    return list_rows(departments_table)


@router.post("/departments", response_model=DepartmentRead, status_code=201)
def create_department(data: DepartmentCreate):
    return _create(departments_table, data)


@router.get("/departments/{row_id}", response_model=DepartmentRead)
def get_department(row_id: str):
    return _or_404(get_row(departments_table, row_id))


@router.put("/departments/{row_id}", response_model=DepartmentRead)
def update_department(row_id: str, data: DepartmentUpdate):
    return _or_404(update_row(departments_table, row_id, data.model_dump()))
