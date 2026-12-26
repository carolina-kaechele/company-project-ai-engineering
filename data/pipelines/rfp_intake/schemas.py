"""Vocabulario y contratos del flujo de RFP.

Fuente de verdad: 09-agentic-workflows/nexova-BRIEFING.es.md del syllabus (§2 y §7).
"""
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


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


# --- Parte 2: borradores y evaluación ----------------------------------------------------


class Currency(StrEnum):
    EUR = "EUR"
    USD = "USD"


# §5: la moneda la decide la sede del cliente
CURRENCY_BY_HQ = {ClientHq.SPAIN: Currency.EUR, ClientHq.MIAMI: Currency.USD}


class SectionStatus(StrEnum):
    DRAFTING = "drafting"
    EVALUATING = "evaluating"
    PASSED = "passed"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class Draft(_Output):
    """Sección de la propuesta. Los compromisos van también como datos: así se comprueban sin
    interpretar el texto, y se comparan entre departamentos."""
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
    currency: Currency | None = None
    # Lo que tiene que confirmar el responsable, como un precio que no está en las tarifas
    to_confirm: list[Text] = Field(default_factory=list, max_length=8)
    # seleccion: días hábiles desde la firma hasta cubrir los puestos
    time_to_close_business_days: int | None = Field(default=None, ge=0, le=1000)
    # capacitacion: día hábil desde la firma en que empieza la formación, si es para las personas
    # que se van a contratar. Vacío si es para otras: entonces no depende de la búsqueda
    training_start_business_day: int | None = Field(default=None, ge=0, le=1000)
    # soporte
    response_sla_hours: int | None = Field(default=None, ge=0, le=1000)
    agents: int | None = Field(default=None, ge=0, le=10_000)


class ReadabilityResult(BaseModel):
    passed: bool = Field(serialization_alias="pass", validation_alias="pass")
    score: float | None
    details: str
    model_config = ConfigDict(populate_by_name=True)


class RelevanceResult(BaseModel):
    passed: bool = Field(serialization_alias="pass", validation_alias="pass")
    missing_aspects: list[str]
    model_config = ConfigDict(populate_by_name=True)


class Violation(BaseModel):
    rule_id: str
    message: str


class ComplianceResult(BaseModel):
    passed: bool = Field(serialization_alias="pass", validation_alias="pass")
    # Las reglas que se han comprobado, no solo las que fallan
    rule_ids: list[str]
    violations: list[Violation]
    model_config = ConfigDict(populate_by_name=True)


class EvaluationResult(BaseModel):
    department_id: DepartmentId
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    overall_pass: bool
    feedback_for_generator: str

    def dump(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)


class DraftedSection(BaseModel):
    """Una sección terminada, haya pasado la evaluación o no."""
    department_id: DepartmentId
    status: SectionStatus
    iterations: int
    draft: Draft
    evaluation: EvaluationResult


# --- Parte 3: aprobación y cierre ------------------------------------------------------------


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    # La decisión se está aplicando: puede haber que volver a redactar
    DECIDING = "deciding"
    APPROVED = "approved"
    REJECTED = "rejected"


class Decision(BaseModel):
    """Lo que contesta el responsable de un departamento. Es lo único que entra al reanudar."""
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "request_changes", "reject"]
    approver: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]
    comment: str | None = Field(default=None, max_length=1000)
    # Solo con approve: el texto corregido a mano
    edited_content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)] | None = None

    # Los plazos corregidos, en días hábiles desde la firma. Son los que se comparan entre secciones
    time_to_close_business_days: int | None = Field(default=None, ge=0, le=1000)
    training_start_business_day: int | None = Field(default=None, ge=0, le=1000)

    @model_validator(mode="after")
    def _explained(self) -> "Decision":
        if self.action != "approve" and not (self.comment or "").strip():
            raise ValueError("Di qué hay que cambiar o por qué se rechaza")
        if self.edited_content is not None and self.action != "approve":
            raise ValueError("El texto corregido solo vale al aprobar")
        return self


class Conflict(BaseModel):
    """Contradicción entre secciones. `trigger_id`, árbitro y regla son los del BRIEFING §7."""
    trigger_id: Literal["ttc-vs-training-window", "support-sla-missing", "currency-mismatch"]
    arbiter: str
    message: str
    # A quién se obliga a cambiar qué
    changes: dict[DepartmentId, str]


class SectionRecord(BaseModel):
    """Una sección tal y como está guardada."""
    department_id: DepartmentId
    draft: Draft
    evaluation: EvaluationResult
    approval_status: ApprovalStatus | None = None
    approver: str | None = None


class FinalDocument(BaseModel):
    ticket_id: str
    client_name: str
    currency: Currency | None
    sections: list[dict]
    # Para Ventas, antes de enviarla. No forma parte del texto
    to_confirm: list[str]
    markdown: str
