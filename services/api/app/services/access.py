"""Roles y departamentos: tablas `roles` y `departments` de TinyDB (data/auth.json).

Un usuario guarda `role_id` y `department_id` por separado; ninguno se deduce del otro.
"""
from uuid import uuid4

from tinydb import Query

from app.access_catalog import (
    DEPARTMENTS_SEED,
    ROLES_SEED,
    Department,
    Role,
    department_id,
    role_id,
)
from app.database import departments_table, roles_table, users_table

Q = Query()

# Rol del modelo anterior (AUTH-01) → rol del BRIEFING
_OLD_ROLES = {"admin": Role.ADMIN, "manager": Role.SUPERVISOR, "user": Role.EMPLOYEE}


class DuplicateCodeError(Exception):
    """Ya existe un rol o departamento con ese código."""


def ensure_access_data() -> None:
    """Crea los roles y departamentos que falten y migra los usuarios antiguos. Idempotente.

    Un usuario antiguo que no es admin se queda sin departamento, y por tanto sin ver datos
    departamentales, hasta que un admin se lo asigne: no se le puede suponer uno.
    """
    for table, rows, make_id in (
        (roles_table, ROLES_SEED, role_id), (departments_table, DEPARTMENTS_SEED, department_id),
    ):
        for row in rows:
            if not table.contains(Q.id == make_id(row["code"])):
                table.insert({"id": make_id(row["code"]), **row})

    for user in users_table.search(~Q.role_id.exists()):
        role = _OLD_ROLES.get(user.get("role"), Role.EMPLOYEE)
        users_table.update({
            "role_id": role_id(role),
            "department_id": department_id(Department.TECHNOLOGY) if role is Role.ADMIN else None,
        }, Q.id == user["id"])


def list_rows(table) -> list[dict]:
    return [dict(doc) for doc in table.all()]


def get_row(table, row_id: str | None) -> dict | None:
    doc = table.get(Q.id == row_id) if row_id else None
    return dict(doc) if doc is not None else None


def create_row(table, data: dict) -> dict:
    if table.contains(Q.code == data["code"]):
        raise DuplicateCodeError
    row = {"id": str(uuid4()), **data}
    table.insert(row)
    return row


def update_row(table, row_id: str, data: dict) -> dict | None:
    return get_row(table, row_id) if table.update(data, Q.id == row_id) else None
