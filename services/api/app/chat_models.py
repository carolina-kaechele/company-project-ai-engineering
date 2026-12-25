"""Sesiones y mensajes del chat de soporte: tablas en Supabase y contratos de la API.

Fuente de verdad: real-time-communication/nexova-BRIEFING.es.md (§3 y §4) del syllabus.
"""
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import CheckConstraint, Column, DateTime, Text
from sqlmodel import Field, SQLModel

from app.inventory_catalog import sql_in

AGENT_ID = "first_line_support"
MESSAGE_MAX = 1000


class SessionStatus(StrEnum):
    ACTIVE = "active"
    INTERRUPTED = "interrupted"
    CLOSED = "closed"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class MessageStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"


def _created_at() -> datetime:
    return Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class ChatSession(SQLModel, table=True):
    __tablename__ = "chat_session"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(SessionStatus)})", name="ck_chat_session_status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    agent_id: str = Field(default=AGENT_ID, max_length=50)
    # id del usuario en TinyDB (sin FK: no hay usuarios en Supabase)
    user_id: str = Field(max_length=36, index=True)
    client_id: str = Field(max_length=100)
    status: str = Field(default=SessionStatus.ACTIVE.value, max_length=20)
    created_at: datetime = _created_at()

    @property
    def session_id(self) -> str:
        return f"chat_{self.id:04d}"


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_message"
    __table_args__ = (
        CheckConstraint(f"role IN ({sql_in(MessageRole)})", name="ck_chat_message_role"),
        CheckConstraint(f"status IN ({sql_in(MessageStatus)})", name="ck_chat_message_status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    chat_id: int = Field(foreign_key="chat_session.id", index=True, ondelete="CASCADE")
    role: str = Field(max_length=20)
    text: str = Field(default="", sa_column=Column(Text, nullable=False))
    status: str = Field(default=MessageStatus.COMPLETED.value, max_length=20)
    created_at: datetime = _created_at()

    @property
    def message_id(self) -> str:
        return f"msg_{self.id:04d}"


class ChatSessionCreate(BaseModel):
    """Body de POST /chat/sessions. user_id sale del token."""
    model_config = ConfigDict(extra="forbid")
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ChatSessionRead(BaseModel):
    session_id: str
    agent_id: str
    user_id: str
    client_id: str
    status: SessionStatus
    created_at: datetime


class ChatMessageRead(BaseModel):
    message_id: str
    role: MessageRole
    text: str
    status: MessageStatus
