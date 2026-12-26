"""Vocabulario y contratos del flujo de RFP.

Fuente de verdad: 09-agentic-workflows/nexova-BRIEFING.es.md del syllabus (§2 y §7).
"""
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Status(StrEnum):
    """Estados del ticket en las tres partes, con los nombres del BRIEFING §2.3."""
    ANALIZANDO = "analizando"
    DESCARTADO = "descartado"
    ANALISIS_COMPLETO = "analisis_completo"
    GENERANDO_BORRADOR = "generando_borrador"
    EN_EVALUACION = "en_evaluación"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    ESPERANDO_APROBACION = "esperando_aprobación"
    TERMINADO = "terminado"


class ClientHq(StrEnum):
    SPAIN = "Spain"
    MIAMI = "Miami"


class DepartmentId(StrEnum):
    SELECCION = "seleccion"
    CAPACITACION = "capacitacion"
    SOPORTE = "soporte"


class DepartmentInfo(BaseModel):
    name: str
    contact: str
    contributes: str


DEPARTMENTS: dict[DepartmentId, DepartmentInfo] = {
    DepartmentId.SELECCION: DepartmentInfo(
        name="Talent Selection Operations", contact="Javier Almeida",
        contributes="roles a cubrir, tiempo estimado de cierre y horas de consultoría necesarias",
    ),
    DepartmentId.CAPACITACION: DepartmentInfo(
        name="Corporate Training", contact="Elena Vargas",
        contributes="programas de formación aplicables, duración y modalidad",
    ),
    DepartmentId.SOPORTE: DepartmentInfo(
        name="Customer Support (outsourcing)", contact="Roberto Díaz",
        contributes="dotación de agentes, turnos y SLA de respuesta comprometido",
    ),
}

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class _Output(BaseModel):
    """Salida de un agente: lo que no esté aquí se rechaza."""
    model_config = ConfigDict(extra="forbid")


class Classification(_Output):
    is_rfp: bool
    reason: Text


class Metadata(_Output):
    client_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    client_hq: ClientHq | None = None
    services_requested: list[DepartmentId] = Field(default_factory=list)
    scope: str | None = Field(default=None, max_length=2000)
    deadline: date | None = None
    budget_range: str | None = Field(default=None, max_length=100)


class Subtask(_Output):
    department_id: DepartmentId
    excerpts: list[Text] = Field(min_length=1, max_length=10)


class WorkPlan(_Output):
    subtasks: list[Subtask]
    # Lo que pide el cliente y no hace ningún departamento de Nexova
    not_covered: list[Text] = Field(default_factory=list, max_length=10)


class KeyAspect(_Output):
    aspect: Text
    # Copiado del documento: sin una cita que exista, el aspecto se descarta
    evidence: Text


class DepartmentAnalysis(_Output):
    key_aspects: list[KeyAspect] = Field(max_length=12)
    # Qué tiene que preparar el responsable
    requests: list[Text] = Field(default_factory=list, max_length=8)
    # Lo que la RFP no dice. Nunca se rellena con una suposición
    open_questions: list[Text] = Field(default_factory=list, max_length=8)


class Section(BaseModel):
    """Lo que le toca a un departamento."""
    department_id: DepartmentId
    contact: str
    analysis: DepartmentAnalysis


class Summary(_Output):
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class Handoff(BaseModel):
    """Contrato con la Parte 2: con esto se redacta, sin volver a abrir el PDF."""
    version: Literal[1] = 1
    ticket_id: str
    metadata: Metadata
    summary: str
    sections: list[Section]
    open_questions: list[str]
