"""Siembra las tres incorporaciones de prueba del BRIEFING, con datos ficticios.

Uso (desde services/api):  uv run seed-onboarding

- Lucía, consultora en Valencia: por su cuenta, en «La empresa».
- Daniel, SDR en Miami: recién llegado, en los trámites.
- Nora, agente de soporte: parada en la confidencialidad con el plazo vencido. Se escala.
"""
import os
import sys
import time
from datetime import date, timedelta
from getpass import getpass

from pydantic import ValidationError
from sqlmodel import Session, select

from app import database
from app.access_catalog import Department, Role
from app.auth_models import UserCreate
from app.onboarding import service
from app.onboarding_models import Onboarding, OnboardingCreate
from app.services.access import ensure_access_data
from app.services.users import create_user, get_user_by_email

STAFF = [
    ("patricia.solis@nexova.example", "Patricia Solís", Role.SUPERVISOR, Department.HUMAN_RESOURCES),
    ("javier.almeida@nexova.example", "Javier Almeida", Role.SUPERVISOR, Department.TALENT_SELECTION),
    ("roberto.diaz@nexova.example", "Roberto Díaz", Role.SUPERVISOR, Department.CUSTOMER_SUPPORT),
    ("responsable.ventas@nexova.example", "Responsable de Ventas", Role.SUPERVISOR, Department.SALES),
    ("lucia.ferrer@nexova.example", "Lucía Ferrer", Role.EMPLOYEE, Department.TALENT_SELECTION),
    ("daniel.ortega@nexova.example", "Daniel Ortega", Role.EMPLOYEE, Department.SALES),
    ("nora.vidal@nexova.example", "Nora Vidal", Role.EMPLOYEE, Department.CUSTOMER_SUPPORT),
]
# persona, responsable, puesto, oficina, días desde que empezó y trámites ya hechos
HIRES = [
    (4, 1, "consultor-seleccion", "valencia", 0, 2),
    (5, 3, "sdr", "miami", 0, 0),
    (6, 2, "agente-soporte", "valencia", 9, 1),
]


def _settle(onboarding_id: int) -> None:
    """Espera a que el agente acabe lo que tiene."""
    for _ in range(300):
        with Session(database.engine) as session:
            if not service.is_running(session, onboarding_id):
                return
        time.sleep(0.05)
    raise RuntimeError("El agente no termina")


def run(password: str) -> int:
    for email, name, role, department in STAFF:
        if get_user_by_email(email) is None:
            create_user(UserCreate(email=email, password=password, name=name), role=role, department=department)
    created = 0
    for hire, manager, position, office, days_ago, paperwork in HIRES:
        person = get_user_by_email(STAFF[hire][0])
        with Session(database.engine, expire_on_commit=False) as session:
            if session.exec(select(Onboarding.id).where(Onboarding.hire_user_id == person["id"])).first():
                continue
            row = service.create(session, person, get_user_by_email(STAFF[manager][0]), OnboardingCreate(
                name=STAFF[hire][1], email=STAFF[hire][0], manager_name=STAFF[manager][1],
                manager_email=STAFF[manager][0], position=position, office=office,
                start_date=date.today() - timedelta(days=days_ago),
            ))
        for _ in range(paperwork):
            _settle(row.id)
            with Session(database.engine) as session:
                service.send_paperwork(session, session.get_one(Onboarding, row.id))
        _settle(row.id)
        created += 1
    service.check_deadlines()
    return created


def main() -> None:
    password = os.environ.get("SEED_USERS_PASSWORD") or getpass("Contraseña de las cuentas de prueba: ")
    database.create_db_and_tables()
    ensure_access_data()
    try:
        print(f"Creadas: {run(password)} incorporaciones.")
    except ValidationError as error:
        sys.exit(f"Contraseña no válida: {error.errors()[0]['msg']}")


if __name__ == "__main__":
    main()
