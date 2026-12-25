"""Siembra 18 entradas de ejemplo en el registro de auditoría (BRIEFING §5).

Uso (desde services/api):  uv run seed-audit

Necesita los usuarios de seed-access. Todas llevan origin = "seed": son de ejemplo y se
distinguen de las reales. Solo se ejecuta una vez, porque el registro no se puede limpiar.
"""
import sys
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app import database
from app.audit_models import AuditEntry
from app.services.audit import Actor, record
from app.services.users import get_user_by_email

ORIGIN = "seed"
TALENT, SALES = "dept_talent_selection", "dept_sales"
JAVIER, MEGAN, SERGIO = "javier.talent", "megan.sales", "sergio.admin"

# persona, acción, tipo de recurso, id, departamento, detalle
ENTRIES = [
    (JAVIER, "vacancy.created", "vacancy", "VAC-441", TALENT, {}),
    (JAVIER, "candidate.profile_viewed", "candidate", "CAND-1001", TALENT, {}),
    (JAVIER, "candidate.profile_viewed", "candidate", "CAND-1002", TALENT, {}),
    (JAVIER, "candidate.status_changed", "candidate", "CAND-1001", TALENT, {"before": "screening", "after": "shortlisted"}),
    (JAVIER, "candidate.status_changed", "candidate", "CAND-1002", TALENT, {"before": "screening", "after": "rejected"}),
    (JAVIER, "candidate.profile_exported", "candidate", "CAND-1001", TALENT, {}),
    (JAVIER, "vacancy.updated", "vacancy", "VAC-441", TALENT, {"field": "deadline"}),
    (JAVIER, "candidate.reassigned", "candidate", "CAND-1003", TALENT, {"before": "consultor-07", "after": "consultor-12"}),
    (JAVIER, "candidate.profile_viewed", "candidate", "CAND-1003", TALENT, {}),
    (JAVIER, "candidate.status_changed", "candidate", "CAND-1001", TALENT, {"before": "shortlisted", "after": "hired"}),
    (MEGAN, "account.status_updated", "account", "ACC-201", SALES, {"before": "prospect", "after": "qualified"}),
    (MEGAN, "deal.status_updated", "deal", "DEAL-88", SALES, {"before": "proposal", "after": "negotiation"}),
    (MEGAN, "deal.status_updated", "deal", "DEAL-88", SALES, {"before": "negotiation", "after": "won"}),
    (MEGAN, "account.status_updated", "account", "ACC-201", SALES, {"before": "qualified", "after": "customer"}),
    (MEGAN, "deal.status_updated", "deal", "DEAL-91", SALES, {"before": "proposal", "after": "lost"}),
    (SERGIO, "user.created", "user", "ejemplo-01", None, {}),
    (SERGIO, "user.assignment_changed", "user", "ejemplo-01", None, {"after": {"department_id": SALES}}),
    (SERGIO, "user.deactivated", "user", "ejemplo-02", None, {}),
]


def run() -> int:
    with Session(database.engine) as session:
        if session.exec(select(AuditEntry.id).where(AuditEntry.origin == ORIGIN).limit(1)).first():
            return 0
    actors = {}
    for name in (JAVIER, MEGAN, SERGIO):
        user = get_user_by_email(f"{name}@nexova.example")
        if user is None:
            sys.exit("Faltan los usuarios de prueba. Créalos antes con: uv run seed-access")
        actors[name] = Actor.user(user, ORIGIN)
    start = datetime.now(UTC) - timedelta(days=len(ENTRIES))
    for day, (person, action, kind, resource_id, department, detail) in enumerate(ENTRIES):
        record(
            actors[person], action, kind, resource_id,
            department_id=department, created_at=start + timedelta(days=day), **detail,
        )
    return len(ENTRIES)


def main() -> None:
    database.create_db_and_tables()
    created = run()
    print(f"{created} entradas creadas." if created else "Las entradas de ejemplo ya estaban.")


if __name__ == "__main__":
    main()
