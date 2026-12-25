"""Tickets de RFP: tablas en Supabase y contratos de la API.

Fuente de verdad: real-time-notification/nexova-BRIEFING.es.md (§2 y §3) del syllabus.

El sistema multiagente de RFP (Hito 9) no está en este monorepo. Esto es solo la base que
las notificaciones necesitan: registrar un ticket en `analyzing` y listarlo. Los nombres
son los del BRIEFING para que el Hito 9 pueda usar las mismas tablas.
"""
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_serializer
from pydantic import Field as PydanticField
from sqlalchemy import JSON, CheckConstraint, Column, DateTime
from sqlmodel import Field, SQLModel

from app.inventory_catalog import sql_in


class RfpStatus(StrEnum):
    ANALYZING = "analyzing"
    INTAKE_COMPLETE = "intake_complete"
    DRAFTING = "drafting"
    UNDER_EVALUATION = "under_evaluation"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    DONE = "done"
    DISCARDED = "discarded"


class ClientHq(StrEnum):
    SPAIN = "Spain"
    MIAMI = "Miami"


class Department(StrEnum):
    """department_id del Hito 9: son los que pueden participar en una propuesta."""
    SELECCION = "seleccion"
    CAPACITACION = "capacitacion"
    SOPORTE = "soporte"


class Rfp(SQLModel, table=True):
    """RFP metadata."""

    __tablename__ = "rfp"
    __table_args__ = (
        CheckConstraint(f"client_hq IN ({sql_in(ClientHq)})", name="ck_rfp_client_hq"),
    )

    id: int | None = Field(default=None, primary_key=True)
    client_name: str = Field(max_length=200)
    client_hq: str = Field(max_length=20)
    services_requested: list[str] = Field(sa_column=Column(JSON, nullable=False))
    scope: str | None = Field(default=None, max_length=2000)
    deadline: date | None = None
    budget_range: str | None = Field(default=None, max_length=100)
    departments_needed: list[str] = Field(sa_column=Column(JSON, nullable=False))


class RfpTicket(SQLModel, table=True):
    """`id` crece con cada alta: es también el id del evento SSE (Last-Event-ID)."""

    __tablename__ = "rfp_ticket"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(RfpStatus)})", name="ck_rfp_ticket_status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    rfp_id: int = Field(foreign_key="rfp.id", index=True, ondelete="RESTRICT")
    status: str = Field(default=RfpStatus.ANALYZING.value, max_length=30)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RfpTicketCreate(BaseModel):
    """Body de POST /rfp/tickets. El estado no se envía: empieza en `analyzing`."""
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
    client_hq: ClientHq
    services_requested: list[str]
    status: RfpStatus
    created_at: datetime

    @field_serializer("created_at")
    def _utc(self, value: datetime) -> str:
        # SQLite devuelve la fecha sin zona; siempre se guarda en UTC
        return value.replace(tzinfo=value.tzinfo or UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
