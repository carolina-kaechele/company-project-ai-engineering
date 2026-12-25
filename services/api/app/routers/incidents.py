import csv

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from app.access_catalog import Capability
from app.auditing import Auditor, get_auditor
from app.deps import get_current_user
from app.errors import ApiError
from app.incident_models import Incident, IncidentCreate, IncidentStatusUpdate
from app.permissions import Access, require
from app.services.incidents import (
    ConfirmationRequiredError,
    InvalidTransitionError,
    change_status,
    create_incident,
    department_of,
    get_incident,
    get_valid_incident,
    incidents_summary,
    list_incidents,
    resolve_ticket_id,
)
from incidents_core.analysis import analyze_rows
from incidents_core.constants import RULES
from incidents_core.export import summary_to_csv
from incidents_core.incident_model import Branch, Category, Origin, Status
from incidents_core.validation import parse_rows

router = APIRouter(
    prefix="/api/incidents",
    tags=["incidents"],
    dependencies=[Depends(get_current_user)],
)

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# Último análisis de cada usuario, en memoria (se pierde al reiniciar el servidor).
# Por usuario: si fuera uno global, cualquiera descargaría el de otra persona
_last_summaries: dict[str, dict] = {}


@router.post("/analyze")
def analyze_incidents(
    file: UploadFile = File(...), current_user: dict = Depends(get_current_user)
) -> dict:
    # Sin async: leer y analizar un CSV grande tarda, y en el event loop pararía toda la API
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="El fichero debe tener extensión .csv.")

    # El tamaño, antes de leerlo. El cuerpo entero ya lo limita app/body_limit.py
    if not file.size:
        raise HTTPException(status_code=400, detail="El fichero está vacío.")
    if file.size > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="El fichero supera el tamaño máximo de 50 MB.")
    content = file.file.read()

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="El fichero no está codificado en UTF-8.") from None

    try:
        rows = parse_rows(text)
    except ValueError as error:
        # Los mensajes de parse_rows nunca incluyen datos de registros
        raise HTTPException(status_code=422, detail=str(error)) from None
    except csv.Error:
        # p. ej. un campo que supera el límite del módulo csv. Sin el mensaje original
        raise HTTPException(
            status_code=422,
            detail="El fichero CSV está mal formado y no se ha podido leer.",
        ) from None

    summary = analyze_rows(rows)
    _last_summaries[current_user["id"]] = summary

    return {
        "filename": file.filename,
        "summary": summary,
        "invalid_rule_labels": RULES,
    }


@router.get("/results/export")
def export_results(current_user: dict = Depends(get_current_user)) -> Response:
    summary = _last_summaries.get(current_user["id"])
    if summary is None:
        raise HTTPException(
            status_code=404,
            detail="Todavía no hay ningún análisis. Sube un CSV primero.",
        )
    return Response(
        content=summary_to_csv(summary),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="results.csv"'},
    )


# --- Gestor de incidencias (docs/CONTEXT-incident-manager-nexova.md) ---
# Los errores de validación de estas rutas son 400 (ver app/errors.py)


def _not_found() -> ApiError:
    # Detail fijo: no se repite el id recibido
    return ApiError(404, "not_found", "Incidencia no encontrada")


@router.post("", response_model=Incident, status_code=201)
def create(
    payload: IncidentCreate,
    access: Access = Depends(require(Capability.CREATE)),
    auditor: Auditor = Depends(get_auditor),
):
    """Alta de incidencia. Empieza en open y es del departamento de quien la registra."""
    if access.department_id is None:
        raise ApiError(403, "no_department", "Todavía no tienes departamento: pídeselo a un admin")
    incident = create_incident(payload, access.department_id)
    auditor.record("incident.created", "incident", incident["id"])
    return incident


@router.get("", response_model=list[Incident])
def read_incidents(
    status: Status | None = None,
    origin: Origin | None = None,
    branch: Branch | None = None,
    category: Category | None = None,
    access: Access = Depends(require(Capability.READ)),
):
    """Las del departamento de quien pide (un admin, todas), con filtros opcionales."""
    return list_incidents(
        status=status, origin=origin, branch=branch, category=category, visible=access.sees
    )


# Antes de /{incident_id}: si no, "summary" se tomaría como un id
@router.get("/summary")
def read_summary(access: Access = Depends(require(Capability.READ))) -> dict:
    """Totales por status, category, origin y branch, con todas las claves aunque valgan 0."""
    return incidents_summary(access.sees)


@router.get("/{incident_id}", response_model=Incident)
def read_incident(incident_id: str, access: Access = Depends(require(Capability.READ))):
    """Por su id o por el número del CSV (NXV-000482). Un registro corrupto se trata como
    inexistente (404), como en el listado."""
    incident = get_valid_incident(resolve_ticket_id(incident_id))
    if incident is None:
        raise _not_found()
    access.ensure_department(department_of(incident))
    return incident


@router.patch("/{incident_id}/status", response_model=Incident)
def update_status(
    incident_id: str,
    payload: IncidentStatusUpdate,
    access: Access = Depends(require(Capability.UPDATE)),
    auditor: Auditor = Depends(get_auditor),
):
    """Solo transiciones de ALLOWED_TRANSITIONS. Actualiza updated_at."""
    incident_id = resolve_ticket_id(incident_id)
    current = get_incident(incident_id)
    if current is None:
        raise _not_found()
    access.ensure_department(department_of(current))
    try:
        incident = change_status(incident_id, payload.status, confirmed=payload.confirmed)
    except ConfirmationRequiredError:
        raise ApiError(
            409, "confirmation_required",
            "Es una queja o afecta a datos personales: confirma que quieres cerrarla",
        ) from None
    except InvalidTransitionError as error:
        raise ApiError(
            400, "invalid_transition", str(error),
            **{"from": error.current, "to": error.new, "allowed": error.allowed},
        ) from None
    if incident is None:
        raise _not_found()
    auditor.record(
        "incident.status_changed", "incident", incident_id, department_id=department_of(incident),
        before=current["status"], after=payload.status,
    )
    return incident
