"""Roles, capacidades y departamentos de Nexova.

Fuente de verdad: roles-permissions/nexova-BRIEFING.es.md del syllabus.

Son dos ejes que no se mezclan:
- El ROL dice qué puede HACER una persona. Lo decide su rango.
- El DEPARTAMENTO dice qué DATOS le competen. No da ni quita acciones.
"""
from enum import StrEnum


class Role(StrEnum):
    EMPLOYEE = "employee"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


class Capability(StrEnum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"  # actualizar y aprobar
    VIEW_AUDIT = "view_audit"  # registro de auditoría de su departamento
    DELETE = "delete"
    ADMINISTER = "administer"  # usuarios, roles y departamentos
    ALL_DEPARTMENTS = "all_departments"


# Rango mínimo para cada capacidad: quien tiene más rango tiene todas las anteriores
MIN_RANK: dict[Capability, int] = {
    Capability.READ: 1,
    Capability.CREATE: 1,
    Capability.UPDATE: 2,
    Capability.VIEW_AUDIT: 2,
    Capability.DELETE: 3,
    Capability.ADMINISTER: 3,
    Capability.ALL_DEPARTMENTS: 3,
}


class Department(StrEnum):
    TALENT_SELECTION = "talent_selection"
    CORPORATE_TRAINING = "corporate_training"
    CUSTOMER_SUPPORT = "customer_support"
    SALES = "sales"
    MARKETING = "marketing"
    HUMAN_RESOURCES = "human_resources"
    TECHNOLOGY = "technology"


ROLES_SEED = [
    {"code": "employee", "name": "Employee", "rank": 1},
    {"code": "supervisor", "name": "Supervisor", "rank": 2},
    {"code": "admin", "name": "Admin", "rank": 3},
]
DEPARTMENTS_SEED = [
    {"code": "talent_selection", "name": "Talent Selection Operations"},
    {"code": "corporate_training", "name": "Corporate Training"},
    {"code": "customer_support", "name": "Customer Support Outsourcing"},
    {"code": "sales", "name": "Sales and Business Development"},
    {"code": "marketing", "name": "Marketing and Communications"},
    {"code": "human_resources", "name": "Human Resources (Internal)"},
    {"code": "technology", "name": "Technology and Infrastructure"},
]


def role_id(code: str) -> str:
    return f"role_{code}"


def department_id(code: str) -> str:
    return f"dept_{code}"


# --- A qué departamento pertenecen los datos que ya existían ----------------------------

# Incidencias: el BRIEFING asigna las notas de incidentes a Soporte
INCIDENTS_DEPARTMENT = department_id(Department.CUSTOMER_SUPPORT)
# Proveedores: el directorio lo pidió y lo mantiene RR. HH. (docs/CONTEXT-suppliers-nexova.md)
SUPPLIERS_DEPARTMENT = department_id(Department.HUMAN_RESOURCES)
RFP_DEPARTMENT = department_id(Department.SALES)
CANDIDATES_DEPARTMENT = department_id(Department.TALENT_SELECTION)
# Quién aprueba cada sección de una propuesta: los nombres del BRIEFING de RFP → departamento
RFP_REVIEW_DEPARTMENTS = {
    "seleccion": department_id(Department.TALENT_SELECTION),
    "capacitacion": department_id(Department.CORPORATE_TRAINING),
    "soporte": department_id(Department.CUSTOMER_SUPPORT),
}
# Activos: según su categoría, así no hace falta una columna nueva en Supabase
ASSET_DEPARTMENTS = {
    "hardware": department_id(Department.TECHNOLOGY),
    "peripherals": department_id(Department.TECHNOLOGY),
    "office_supplies": department_id(Department.HUMAN_RESOURCES),
    "training_materials": department_id(Department.CORPORATE_TRAINING),
}
