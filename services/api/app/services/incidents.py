"""Acceso a la tabla incidents (data/incidents.json).

Las incidencias se identifican por "id" (uuid4 en string), no por el doc_id de TinyDB.
No lanza HTTPException: los errores de negocio son excepciones propias que el
router traduce (InvalidTransitionError → 400).
"""
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from pydantic import ValidationError
from tinydb import Query

from app.access_catalog import INCIDENTS_DEPARTMENT
from app.database import incident_seed_log_table, incidents_table
from app.incident_models import Incident, IncidentCreate
from incidents_core.incident_model import (
    ALLOWED_TRANSITIONS,
    BRANCHES,
    CATEGORIES,
    ORIGINS,
    STATUSES,
)

logger = logging.getLogger(__name__)

I = Query()

# El cambio de estado lee, comprueba la transición y escribe: sin lock, dos PATCH
# simultáneos podrían saltarse ALLOWED_TRANSITIONS
_write_lock = Lock()


class InvalidTransitionError(Exception):
    """La transición de estado no está en ALLOWED_TRANSITIONS."""

    def __init__(self, current: str | None, new: str):
        # .get(): un registro corrupto puede traer un estado desconocido o ninguno
        allowed = sorted(ALLOWED_TRANSITIONS.get(current, ()))
        if allowed:
            reason = f"desde «{current}» solo se puede pasar a: {', '.join(allowed)}"
        elif current in ALLOWED_TRANSITIONS:
            reason = f"«{current}» es un estado final"
        else:
            reason = "el estado actual de la incidencia no es válido"
        super().__init__(f"No se puede pasar de «{current}» a «{new}»: {reason}")
        self.current = current
        self.new = new
        self.allowed = allowed


# Quejas y datos de personas: el BRIEFING pide que nadie las cierre sin confirmarlo
SENSITIVE_CATEGORIES = frozenset({"client_complaint", "candidate_issue", "staff_issue"})


class ConfirmationRequiredError(Exception):
    """Cerrar esta incidencia no se puede deshacer y necesita confirmación de una persona."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def department_of(incident: dict) -> str:
    return incident.get("department_id") or INCIDENTS_DEPARTMENT


def create_incident(data: IncidentCreate, department_id: str = INCIDENTS_DEPARTMENT) -> dict:
    """Toda incidencia nueva empieza en open, con created_at = updated_at."""
    now = _now()
    incident = {
        "id": str(uuid4()),
        **data.model_dump(mode="json"),
        "department_id": department_id,
        "status": "open",
        "created_at": now,
        "updated_at": now,
    }
    incidents_table.insert(incident)
    return incident


def _is_valid(doc: dict, context: str) -> bool:
    """Valida el documento contra Incident. Si está corrupto, lo avisa en el log con solo
    su id (nunca su contenido) para que no tumbe la respuesta."""
    try:
        Incident.model_validate(dict(doc))
    except ValidationError:
        logger.warning("Incidencia con datos no válidos omitida %s: %s", context, doc.get("id"))
        return False
    return True


def list_incidents(
    status: str | None = None,
    origin: str | None = None,
    branch: str | None = None,
    category: str | None = None,
    visible: Callable[[str], bool] = lambda _department_id: True,
) -> list[dict]:
    """Filtros opcionales combinados con AND. Las más recientes primero."""
    filters = {"status": status, "origin": origin, "branch": branch, "category": category}
    active = {field: value for field, value in filters.items() if value is not None}

    docs = incidents_table.search(I.fragment(active)) if active else incidents_table.all()
    incidents = []
    for doc in docs:
        # Un registro corrupto no tumba el listado: se omite y se avisa (solo el id)
        if visible(department_of(doc)) and _is_valid(doc, "del listado"):
            incidents.append(dict(doc))
    return sorted(incidents, key=lambda d: d.get("created_at") or "", reverse=True)


def get_incident(incident_id: str) -> dict | None:
    """Documento tal cual, aunque esté corrupto (change_status lo necesita así)."""
    doc = incidents_table.get(I.id == incident_id)
    return dict(doc) if doc is not None else None


def get_valid_incident(incident_id: str) -> dict | None:
    """Para el detalle: None si no existe o si está corrupto, igual que el listado lo omite."""
    incident = get_incident(incident_id)
    if incident is None or not _is_valid(incident, "del detalle"):
        return None
    return incident


def incidents_summary(visible: Callable[[str], bool] = lambda _department_id: True) -> dict:
    """Totales por status, category, origin y branch. Siempre con todas las claves."""
    by_status = {key: 0 for key in STATUSES}
    by_category = {key: 0 for key in CATEGORIES}
    by_origin = {key: 0 for key in ORIGINS}
    by_branch = {key: 0 for key in BRANCHES}

    docs = [doc for doc in incidents_table.all() if visible(department_of(doc))]
    for doc in docs:
        # .get(): un registro corrupto (clave ausente o valor desconocido) no suma en
        # ese desglose, pero no tumba el resumen
        for counts, field in (
            (by_status, "status"),
            (by_category, "category"),
            (by_origin, "origin"),
            (by_branch, "branch"),
        ):
            value = doc.get(field)
            if value in counts:
                counts[value] += 1

    return {
        "total": len(docs),
        "by_status": by_status,
        "by_category": by_category,
        "by_origin": by_origin,
        "by_branch": by_branch,
    }


def change_status(incident_id: str, new_status: str, *, confirmed: bool = False) -> dict | None:
    """Aplica la transición y actualiza updated_at. None si la incidencia no existe."""
    with _write_lock:
        incident = get_incident(incident_id)
        if incident is None:
            return None

        current = incident.get("status")
        if new_status not in ALLOWED_TRANSITIONS.get(current, ()):
            raise InvalidTransitionError(current, new_status)

        final = not ALLOWED_TRANSITIONS[new_status]
        if final and incident.get("category") in SENSITIVE_CATEGORIES and not confirmed:
            raise ConfirmationRequiredError

        incidents_table.update({"status": new_status, "updated_at": _now()}, I.id == incident_id)

    return get_incident(incident_id)


def resolve_ticket_id(ticket_id: str) -> str:
    """Id de la incidencia a partir del ticket_id del CSV (NXV-000482), que el seed guarda en
    incident_seed_log. Si no está ahí, se devuelve igual: ya es el uuid de la incidencia."""
    log = incident_seed_log_table.get(I.ticket_id == ticket_id)
    return log["incident_id"] if log is not None else ticket_id
