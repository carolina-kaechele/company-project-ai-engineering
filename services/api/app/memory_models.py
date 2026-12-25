"""Memoria del agente: tablas propias en Supabase. Nunca en Qdrant: la colección de
conocimiento de la empresa es de solo lectura para el agente.

- `agent_memory`: lo que el agente recuerda ahora mismo. Se fusiona, caduca y se puede olvidar.
- `memory_proposal`: el rastro. Una fila por propuesta, se apruebe o no. No se borra.
"""
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, DateTime, Index, UniqueConstraint, text
from sqlmodel import Field, SQLModel

from app.inventory_catalog import sql_in


class MemoryKind(StrEnum):
    """Lo único que merece la pena recordar, según el BRIEFING."""
    ESCALATION_PROCEDURE = "escalation_procedure"
    CLIENT_PREFERENCE = "client_preference"
    INCIDENT_PATTERN = "incident_pattern"


class Outcome(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"  # aprobada con cambios de la persona
    REJECTED = "rejected"
    DISCARDED = "discarded"  # sin una decisión clara: por defecto, no se guarda
    BLOCKED = "blocked"  # la persona la aprobó, pero contiene algo que nunca se guarda


def _when(**kwargs) -> Column:
    return Column(DateTime(timezone=True), **kwargs)


class AgentMemory(SQLModel, table=True):
    __tablename__ = "agent_memory"
    __table_args__ = (
        CheckConstraint(f"kind IN ({sql_in(MemoryKind)})", name="ck_agent_memory_kind"),
        # Un tema, una memoria: lo nuevo sustituye a lo viejo en vez de acumularse
        UniqueConstraint("department_id", "topic", name="uq_agent_memory_topic"),
    )

    id: int | None = Field(default=None, primary_key=True)
    department_id: str = Field(max_length=60, index=True)
    kind: str = Field(max_length=30)
    # Raíces de las palabras del asunto, ordenadas: para fusionar y para buscar
    topic: str = Field(max_length=300)
    subject: str = Field(max_length=120)
    fact: str = Field(max_length=300)
    proposal_id: int = Field(foreign_key="memory_proposal.id")
    approved_by: str = Field(max_length=320)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_when(nullable=False))
    last_used_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_when(nullable=False))
    uses: int = 0


class MemoryProposal(SQLModel, table=True):
    __tablename__ = "memory_proposal"
    __table_args__ = (
        CheckConstraint(f"outcome IN ({sql_in(Outcome)})", name="ck_memory_proposal_outcome"),
        # Una sola pendiente por conversación, también si llegan dos mensajes a la vez
        Index(
            "uq_memory_proposal_pending", "session_id", unique=True,
            postgresql_where=text("outcome = 'pending'"), sqlite_where=text("outcome = 'pending'"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(max_length=40)
    department_id: str = Field(max_length=60, index=True)
    user_id: str = Field(max_length=36)
    user_name: str = Field(max_length=320)
    kind: str = Field(max_length=30)
    subject: str = Field(max_length=120)
    fact: str = Field(max_length=300)
    reason: str = Field(max_length=200)
    # El mensaje del que salió y el que la decidió
    origin_message: str = Field(max_length=1000)
    decision_message: str | None = Field(default=None, max_length=1000)
    outcome: str = Field(default=Outcome.PENDING.value, max_length=20)
    saved_fact: str | None = Field(default=None, max_length=300)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_when(nullable=False))
    decided_at: datetime | None = Field(default=None, sa_column=_when())
