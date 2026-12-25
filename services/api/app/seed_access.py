"""Siembra los usuarios y las notas internas del BRIEFING de Roles y Permisos.

Uso (desde services/api):  uv run seed-access

Pide la contraseña común de los usuarios de prueba, o la lee de SEED_USERS_PASSWORD. Es
idempotente. Los roles y departamentos no hace falta sembrarlos: la API los crea al arrancar.
"""
import os
import sys
from getpass import getpass

from pydantic import ValidationError
from tinydb import Query

from app.access_catalog import Department, Role, department_id
from app.auth_models import UserCreate
from app.database import internal_reports_table
from app.routers.internal_reports import new_report
from app.services.access import ensure_access_data
from app.services.users import create_user, get_user_by_email

USERS_SEED = [
    {"email": "javier.talent@nexova.example", "role": "supervisor", "department": "talent_selection", "name": "Javier Almeida"},
    {"email": "megan.sales@nexova.example", "role": "supervisor", "department": "sales", "name": "Megan Clarke"},
    {"email": "elena.training@nexova.example", "role": "employee", "department": "corporate_training", "name": "Elena Vargas"},
    {"email": "patricia.hr@nexova.example", "role": "employee", "department": "human_resources", "name": "Patricia Solís"},
    {"email": "sergio.admin@nexova.example", "role": "admin", "department": "technology", "name": "Sergio Molina"},
]
INTERNAL_REPORTS_SEED = [
    {
        "department": "talent_selection",
        "title": "Search #441 — screening bottleneck",
        "body": "48 CVs pending consultant review. No candidate PII in this note.",
    },
    {
        "department": "sales",
        "title": "HubSpot hygiene — stale opportunities",
        "body": "12 opportunities with no activity in 14 days. Follow-up sequence proposed.",
    },
]


def run(password: str) -> dict:
    ensure_access_data()
    created = {"users": 0, "reports": 0}
    for row in USERS_SEED:
        if get_user_by_email(row["email"]) is None:
            create_user(
                UserCreate(email=row["email"], password=password, name=row["name"]),
                role=Role(row["role"]), department=Department(row["department"]),
            )
            created["users"] += 1
    author = get_user_by_email("sergio.admin@nexova.example")["id"]
    for row in INTERNAL_REPORTS_SEED:
        if not internal_reports_table.contains(Query().title == row["title"]):
            new_report(department_id(row["department"]), row["title"], row["body"], author)
            created["reports"] += 1
    return created


def main() -> None:
    password = os.environ.get("SEED_USERS_PASSWORD") or getpass("Contraseña de los usuarios de prueba: ")
    try:
        created = run(password)
    except ValidationError as error:
        sys.exit(f"Contraseña no válida: {error.errors()[0]['msg']}")
    print(f"Creados: {created['users']} usuarios y {created['reports']} notas internas.")


if __name__ == "__main__":
    main()
