"""Etapas, plazos, aprobadores y accesos del BRIEFING de onboarding-orchestrator."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.access_catalog import Department


class Stage(StrEnum):
    WELCOME = "welcome"
    NDA = "nda"
    COMPANY = "company"
    OPERATIONS = "operations"
    ROLE = "role"
    WAYS_OF_WORKING = "ways_of_working"
    GUIDELINES = "guidelines"
    CLOSING = "closing"
    DONE = "done"


class WaitingFor(StrEnum):
    HR = "hr"  # cualquiera de RR. HH. marca un trámite
    HIRE = "hire"
    MANAGER = "manager"  # su responsable directo, y nadie más
    PEOPLE_LEAD = "people_lead"  # Patricia Solís


@dataclass(frozen=True)
class StageInfo:
    name: str
    day: int  # día hábil en que vence, contando el de inicio como 1
    pass_ratio: float | None = None  # solo las de contenido


STAGES: dict[Stage, StageInfo] = {
    Stage.WELCOME: StageInfo("Bienvenida y trámites", 1),
    Stage.NDA: StageInfo("Acuerdo de confidencialidad", 2),
    Stage.COMPANY: StageInfo("La empresa", 3, 0.8),
    Stage.OPERATIONS: StageInfo("Cómo operamos", 4, 0.8),
    Stage.ROLE: StageInfo("Tu función", 6, 0.8),
    Stage.WAYS_OF_WORKING: StageInfo("Cómo trabajamos", 7, 0.8),
    # La confidencialidad no admite aproximaciones
    Stage.GUIDELINES: StageInfo("Lineamientos", 7, 1.0),
    Stage.CLOSING: StageInfo("Accesos y cierre", 8),
}
ORDER = list(STAGES)
CONTENT = [stage for stage, info in STAGES.items() if info.pass_ratio]
FAILURES_BEFORE_NOTICE = 2

# Sin esto no se pide ningún acceso. No es negociable
REQUIRED_FOR_ACCESS = (Stage.NDA, Stage.GUIDELINES)

_EVERYONE = ("Slack", "Google Workspace")
SYSTEMS: dict[str, tuple[str, ...]] = {
    Department.TALENT_SELECTION: ("ATS", *_EVERYONE),
    Department.SALES: ("HubSpot", *_EVERYONE),
    Department.CUSTOMER_SUPPORT: ("Helpdesk", *_EVERYONE),
    Department.MARKETING: ("HubSpot", *_EVERYONE),
    Department.CORPORATE_TRAINING: _EVERYONE,
    Department.HUMAN_RESOURCES: _EVERYONE,
    Department.TECHNOLOGY: ("ATS", "HubSpot", "Helpdesk", *_EVERYONE),
}

# Puestos con documento oficial en docs/onboarding/funciones/. Para añadir uno: su documento, sus
# preguntas en comprobaciones.json y una línea aquí
POSITIONS: dict[str, tuple[str, str]] = {
    "consultor-seleccion": ("Consultor de selección", Department.TALENT_SELECTION),
    "sdr": ("SDR", Department.SALES),
    "agente-soporte": ("Agente de soporte", Department.CUSTOMER_SUPPORT),
}


class Office(StrEnum):
    VALENCIA = "valencia"
    MIAMI = "miami"


_ZONES = {Office.VALENCIA: ZoneInfo("Europe/Madrid"), Office.MIAMI: ZoneInfo("America/New_York")}
_END_OF_DAY = time(18, 0)


def due_at(stage: Stage, start: date, office: str) -> datetime:
    """A las 18:00 de su oficina. Días hábiles de lunes a viernes: no descuenta festivos."""
    day = start
    while day.weekday() > 4:
        day += timedelta(days=1)
    for _ in range(STAGES[stage].day - 1):
        day += timedelta(days=1)
        while day.weekday() > 4:
            day += timedelta(days=1)
    return datetime.combine(day, _END_OF_DAY, tzinfo=_ZONES[Office(office)])
