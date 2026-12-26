"""Tickets de RFP: tablas en Supabase y contratos de la API.

Fuentes de verdad, en el syllabus:
- 09-agentic-workflows/nexova-BRIEFING.es.md: entidades y estados (data/pipelines/rfp_intake/schemas.py)
- real-time-notification/nexova-BRIEFING.es.md (§2 y §3): el evento `rfp_ticket_created`, que
  llama a los mismos estados en inglés
"""
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints, field_serializer
from pydantic import Field as PydanticField
from sqlalchemy import JSON, CheckConstraint, Column, DateTime, Engine, Text, UniqueConstraint, inspect, text
from sqlmodel import Field, SQLModel

from app.agent import rag_import  # noqa: F401  (pone data/ en el path)
from app.inventory_catalog import sql_in
from data.pipelines.rfp_intake.schemas import ApprovalStatus, ClientHq, Status
from data.pipelines.rfp_intake.schemas import DepartmentId as Department


class EventStatus(StrEnum):
    """Los estados tal y como los nombra el BRIEFING de las notificaciones."""
    ANALYZING = "analyzing"
    INTAKE_COMPLETE = "intake_complete"
    DRAFTING = "drafting"
    UNDER_EVALUATION = "under_evaluation"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    DONE = "done"
    DISCARDED = "discarded"


EVENT_STATUS = {
    Status.ANALIZANDO: EventStatus.ANALYZING,
    Status.DESCARTADO: EventStatus.DISCARDED,
    Status.ANALISIS_COMPLETO: EventStatus.INTAKE_COMPLETE,
    Status.GENERANDO_BORRADOR: EventStatus.DRAFTING,
    Status.EN_EVALUACION: EventStatus.UNDER_EVALUATION,
    Status.NEEDS_HUMAN_REVIEW: EventStatus.UNDER_EVALUATION,
    Status.ESPERANDO_APROBACION: EventStatus.WAITING_FOR_APPROVAL,
    Status.TERMINADO: EventStatus.DONE,
}


def _now_column(nullable: bool = False) -> Column:
    return Column(DateTime(timezone=True), nullable=nullable)


def _json(default: Any) -> Any:
    return Field(default_factory=default, sa_column=Column(JSON, nullable=False))


class Rfp(SQLModel, table=True):
    """RFP metadata. Al subir el PDF está vacía: la rellena el extractor de metadatos."""

    __tablename__ = "rfp"
    __table_args__ = (
        CheckConstraint(f"client_hq IN ({sql_in(ClientHq)})", name="ck_rfp_client_hq"),
    )

    id: int | None = Field(default=None, primary_key=True)
    client_name: str | None = Field(default=None, max_length=200)
    client_hq: str | None = Field(default=None, max_length=20)
    services_requested: list[str] = _json(list)
    scope: str | None = Field(default=None, max_length=2000)
    deadline: date | None = None
    budget_range: str | None = Field(default=None, max_length=100)
    departments_needed: list[str] = _json(list)
    readability: dict | None = Field(default=None, sa_column=Column(JSON))
    # El documento contiene frases que intentan dar órdenes al sistema
    suspicious: bool = False


class RfpTicket(SQLModel, table=True):
    __tablename__ = "rfp_ticket"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(Status)})", name="ck_rfp_ticket_status"),
        UniqueConstraint("event_seq", name="uq_rfp_ticket_event_seq"),
    )

    id: int | None = Field(default=None, primary_key=True)
    rfp_id: int = Field(foreign_key="rfp.id", index=True, ondelete="RESTRICT")
    status: str = Field(default=Status.ANALIZANDO.value, max_length=30)
    # Orden en que se avisó: es el id del evento SSE (Last-Event-ID). Vacío si aún no se ha avisado
    event_seq: int | None = None
    # Relativa a data/raw/
    raw_pdf_path: str | None = Field(default=None, max_length=200)
    file_name: str | None = Field(default=None, max_length=200)
    # Por qué se descartó, o qué falló. Con error, el estado no cambia: se puede reintentar
    status_reason: str | None = Field(default=None, max_length=700)
    failed: bool = False
    # Contrato con la Parte 2 (schemas.Handoff). Que exista es la señal de que puede empezar
    handoff: dict | None = Field(default=None, sa_column=Column(JSON))
    # Conflictos abiertos entre secciones (schemas.Conflict)
    conflicts: list[dict] | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_now_column())
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_now_column())

    @property
    def ticket_id(self) -> str:
        return f"tkt_{self.id:04d}"


class DepartmentSection(SQLModel, table=True):
    """Lo que aporta un departamento: aspectos clave (Parte 1), borrador y evaluación (Parte 2) y firma
    (Parte 3)."""

    __tablename__ = "department_section"
    __table_args__ = (
        CheckConstraint(f"department_id IN ({sql_in(Department)})", name="ck_department_section_department"),
        UniqueConstraint("ticket_id", "department_id", name="uq_department_section"),
    )

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: int = Field(foreign_key="rfp_ticket.id", index=True, ondelete="CASCADE")
    department_id: str = Field(max_length=30)
    contact: str = Field(max_length=100)
    key_aspects: list[dict] = _json(list)
    requests: list[str] = _json(list)
    open_questions: list[str] = _json(list)
    # Parte 2. Vacío hasta que empieza a redactarse
    section_status: str | None = Field(default=None, max_length=30)
    iterations: int | None = None
    # schemas.Draft y schemas.EvaluationResult
    draft_content: dict | None = Field(default=None, sa_column=Column(JSON))
    evaluation_results: dict | None = Field(default=None, sa_column=Column(JSON))
    # Parte 3
    approval_status: str | None = Field(default=None, max_length=20)
    approver: str | None = Field(default=None, max_length=320)
    approved_at: datetime | None = Field(default=None, sa_column=_now_column(nullable=True))
    # El motivo de la persona, o por qué se le vuelve a preguntar
    review_message: str | None = Field(default=None, max_length=1500)


class RfpFinalDocument(SQLModel, table=True):
    """El documento con todas las secciones firmadas (schemas.FinalDocument)."""

    __tablename__ = "rfp_final_document"

    ticket_id: int = Field(foreign_key="rfp_ticket.id", primary_key=True, ondelete="CASCADE")
    sections: list[dict] = _json(list)
    currency: str | None = Field(default=None, max_length=3)
    to_confirm: list[str] = _json(list)
    markdown: str = Field(sa_column=Column(Text, nullable=False))
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_now_column())


class RfpNodeRun(SQLModel, table=True):
    """Trazabilidad: qué agente hizo qué, con qué y en qué orden."""

    __tablename__ = "rfp_node_run"

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: int = Field(foreign_key="rfp_ticket.id", index=True, ondelete="CASCADE")
    agent: str = Field(max_length=60)
    started_at: datetime = Field(sa_column=_now_column())
    duration_ms: int
    input: dict = _json(dict)
    output: dict | None = Field(default=None, sa_column=Column(JSON))
    error: str | None = Field(default=None, max_length=100)


def upgrade_rfp_tables(engine: Engine) -> None:
    """Pone al día las tablas de cuando solo existían las notificaciones. create_all() crea tablas,
    pero no cambia las que ya hay. No hace nada si ya están al día."""
    tables = inspect(engine)
    if engine.dialect.name != "postgresql" or not tables.has_table("rfp_ticket"):
        return
    # Columnas que han ido añadiendo las partes siguientes. Todas admiten NULL
    def add_missing(table) -> None:
        existing = {column["name"] for column in tables.get_columns(table.name)}
        with engine.begin() as db:
            for column in table.columns:
                if column.name not in existing:
                    kind = column.type.compile(engine.dialect)
                    db.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {kind}"))

    if tables.has_table(DepartmentSection.__tablename__):
        add_missing(DepartmentSection.__table__)
        add_missing(RfpTicket.__table__)
    if "event_seq" in {column["name"] for column in tables.get_columns("rfp_ticket")}:
        return
    rename = " ".join(
        f"WHEN '{old.value}' THEN '{new.value}'" for new, old in EVENT_STATUS.items() if new != Status.NEEDS_HUMAN_REVIEW
    )
    with engine.begin() as db:
        for statement in (
            "ALTER TABLE rfp ALTER COLUMN client_name DROP NOT NULL, ALTER COLUMN client_hq DROP NOT NULL, "
            "ADD COLUMN readability JSON, ADD COLUMN suspicious BOOLEAN NOT NULL DEFAULT false",
            "ALTER TABLE rfp_ticket DROP CONSTRAINT ck_rfp_ticket_status, ADD COLUMN event_seq INTEGER, "
            "ADD COLUMN raw_pdf_path VARCHAR(200), ADD COLUMN file_name VARCHAR(200), "
            "ADD COLUMN status_reason VARCHAR(700), ADD COLUMN failed BOOLEAN NOT NULL DEFAULT false, "
            "ADD COLUMN handoff JSON, ADD COLUMN conflicts JSON, ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now()",
            f"UPDATE rfp_ticket SET event_seq = id, updated_at = created_at, status = CASE status {rename} END",
            f"ALTER TABLE rfp_ticket ADD CONSTRAINT ck_rfp_ticket_status CHECK (status IN ({sql_in(Status)})), "
            "ADD CONSTRAINT uq_rfp_ticket_event_seq UNIQUE (event_seq)",
        ):
            db.execute(text(statement))


NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RfpTicketCreate(BaseModel):
    """Body de POST /rfp/tickets, para registrar a mano una RFP sin PDF. Empieza en `analizando`."""
    model_config = ConfigDict(extra="forbid")
    client_name: NonEmpty
    client_hq: ClientHq
    services_requested: list[Department] = PydanticField(min_length=1)
    scope: str | None = PydanticField(default=None, max_length=2000)
    deadline: date | None = None
    budget_range: str | None = PydanticField(default=None, max_length=100)


class RfpTicketEvent(BaseModel):
    """`data` de rfp_ticket_created: exactamente los campos del BRIEFING §3."""
    ticket_id: str
    rfp_id: str
    client_name: str
    client_hq: ClientHq | None
    services_requested: list[str]
    status: EventStatus
    created_at: datetime

    @field_serializer("created_at")
    def _utc(self, value: datetime) -> str:
        # SQLite devuelve la fecha sin zona; siempre se guarda en UTC
        return value.replace(tzinfo=value.tzinfo or UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Respuestas del panel de Ventas ------------------------------------------------------


class TicketSummary(BaseModel):
    ticket_id: str
    status: Status
    status_reason: str | None
    failed: bool
    # Hay agentes trabajando: el estado va a cambiar solo
    running: bool
    file_name: str | None
    client_name: str | None
    client_hq: ClientHq | None
    services_requested: list[Department]
    created_at: datetime
    updated_at: datetime


class SectionRead(BaseModel):
    department_id: Department
    department_name: str
    contact: str
    key_aspects: list[dict]
    requests: list[str]
    open_questions: list[str]
    section_status: str | None
    iterations: int | None
    draft_content: dict | None
    evaluation_results: dict | None
    approval_status: ApprovalStatus | None
    approver: str | None
    approved_at: datetime | None
    review_message: str | None


class ConflictRead(BaseModel):
    trigger_id: str
    arbiter: str
    message: str


class TicketDetail(TicketSummary):
    scope: str | None
    deadline: date | None
    budget_range: str | None
    readability: dict | None
    suspicious: bool
    summary: str | None
    open_questions: list[str]
    sections: list[SectionRead]
    conflicts: list[ConflictRead]


class NodeRunRead(BaseModel):
    agent: str
    started_at: datetime
    duration_ms: int
    input: dict
    output: dict | None
    error: str | None


class ReviewItem(BaseModel):
    """Lo mínimo para decidir sobre una sección sin releer la RFP."""
    ticket_id: str
    client_name: str | None
    client_hq: ClientHq | None
    deadline: date | None
    summary: str | None
    ticket_failed: bool
    section: SectionRead


class DecisionCreate(BaseModel):
    """Body de la decisión. Quién decide sale del token."""
    model_config = ConfigDict(extra="forbid")
    action: Annotated[str, StringConstraints(pattern="^(approve|request_changes|reject)$")]
    comment: str | None = PydanticField(default=None, max_length=1000)
    edited_content: str | None = PydanticField(default=None, min_length=1, max_length=6000)
    time_to_close_business_days: int | None = PydanticField(default=None, ge=0, le=1000)
    training_start_business_day: int | None = PydanticField(default=None, ge=0, le=1000)


class ReopenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class FinalDocumentRead(BaseModel):
    ticket_id: str
    currency: str | None
    sections: list[dict]
    to_confirm: list[str]
    markdown: str
    generated_at: datetime
