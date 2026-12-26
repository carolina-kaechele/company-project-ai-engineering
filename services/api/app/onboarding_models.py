"""Incorporaciones: tablas y contratos de la API (BRIEFING de onboarding-orchestrator).

Aquí no hay sitio para un DNI, una cuenta o un salario: de los trámites solo se guarda su estado.
"""
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from pydantic import Field as PydanticField
from sqlalchemy import JSON, Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.onboarding.catalog import POSITIONS, Office, Stage, WaitingFor
from app.sensitive import find_sensitive


def _when(**kwargs) -> Column:
    return Column(DateTime(timezone=True), **kwargs)


def _now() -> datetime:
    return datetime.now(UTC)


class Onboarding(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    hire_user_id: str = Field(max_length=36, unique=True)
    hire_name: str = Field(max_length=120)
    manager_user_id: str = Field(max_length=36, index=True)
    manager_name: str = Field(max_length=120)
    position: str = Field(max_length=60)
    office: str = Field(max_length=20)
    start_date: date
    # Lo que se ve. Por dónde va el agente está en su checkpoint
    stage: str = Field(default=Stage.WELCOME.value, max_length=30, index=True)
    waiting_for: str = Field(default=WaitingFor.HR.value, max_length=20)
    attempt: int = 0
    review: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    comment: str | None = Field(default=None, max_length=1000)
    # {etapa: cuándo se completó}
    completed: dict[str, str] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))
    closed_at: datetime | None = Field(default=None, sa_column=_when(nullable=True))


class OnboardingEvent(SQLModel, table=True):
    """Lo que le llega al agente, por orden. Se guarda antes de tratarlo: si la API se para, al
    arrancar sigue con lo que quedó pendiente."""

    __tablename__ = "onboarding_event"

    id: int | None = Field(default=None, primary_key=True)
    onboarding_id: int = Field(foreign_key="onboarding.id", index=True, ondelete="CASCADE")
    payload: dict = Field(sa_column=Column(JSON, nullable=False))
    handled: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


class OnboardingNotice(SQLModel, table=True):
    """Recordatorios y escalados. `key` impide mandar dos veces el mismo."""

    __tablename__ = "onboarding_notice"
    __table_args__ = (UniqueConstraint("onboarding_id", "key", name="uq_onboarding_notice_key"),)

    id: int | None = Field(default=None, primary_key=True)
    onboarding_id: int = Field(foreign_key="onboarding.id", index=True, ondelete="CASCADE")
    key: str = Field(max_length=80)
    recipient: str = Field(max_length=20)  # WaitingFor: hire, manager o people_lead
    message: str = Field(max_length=400)
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


class OnboardingQuestion(SQLModel, table=True):
    __tablename__ = "onboarding_question"

    id: int | None = Field(default=None, primary_key=True)
    onboarding_id: int = Field(foreign_key="onboarding.id", index=True, ondelete="CASCADE")
    question: str = Field(max_length=500)
    # pending → answered (material oficial) | escalated → replied (una persona)
    status: str = Field(default="pending", max_length=20, index=True)
    answer: str | None = Field(default=None, max_length=2000)
    source: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


class AccessRequest(SQLModel, table=True):
    __tablename__ = "onboarding_access_request"
    __table_args__ = (UniqueConstraint("onboarding_id", "system", name="uq_onboarding_access"),)

    id: int | None = Field(default=None, primary_key=True)
    onboarding_id: int = Field(foreign_key="onboarding.id", index=True, ondelete="CASCADE")
    system: str = Field(max_length=40)
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


# --- API -------------------------------------------------------------------------------------


def _clean(text: str) -> str:
    if find_sensitive(text):
        raise ValueError("No escribas aquí documentos de identidad, datos bancarios ni salarios")
    return text


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class OnboardingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=320)]
    manager_name: Name
    manager_email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=320)]
    position: str
    office: Office
    start_date: date

    _no_sensitive = field_validator("name", "manager_name")(_clean)

    @field_validator("position")
    @classmethod
    def _documented(cls, value: str) -> str:
        if value not in POSITIONS:
            raise ValueError("Ese puesto no tiene material oficial")
        return value


class PaperworkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["welcome", "nda"]


class AnswersCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Stage
    attempt: int
    answers: dict[Annotated[str, StringConstraints(max_length=60)], Annotated[str, StringConstraints(max_length=300)]] = (
        PydanticField(max_length=10)
    )


class QuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class DecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["role", "closing"]
    action: Literal["approve", "reject"]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def _explained(self) -> "DecisionCreate":
        if self.action == "reject" and not self.comment:
            raise ValueError("Di qué falta para poder aprobarlo")
        return self


class ReplyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class StageRead(BaseModel):
    stage: Stage
    name: str
    due_at: datetime
    completed_at: datetime | None


class NoticeRead(BaseModel):
    recipient: WaitingFor
    message: str
    created_at: datetime


class QuestionRead(BaseModel):
    id: int
    question: str
    status: str
    answer: str | None
    source: str | None
    created_at: datetime


class OnboardingSummary(BaseModel):
    id: int
    name: str
    position: str
    department_id: str
    office: Office
    manager_name: str
    start_date: date
    stage: Stage
    stage_name: str
    waiting_for: WaitingFor | None
    due_at: datetime | None
    overdue: bool
    # El agente está trabajando: la pantalla vuelve a preguntar sola
    running: bool
    closed_at: datetime | None


class OnboardingDetail(OnboardingSummary):
    stages: list[StageRead]
    comment: str | None
    notices: list[NoticeRead]
    questions: list[QuestionRead]
    access_requests: list[str]
    # Etapas que faltan para poder pedir accesos
    access_missing: list[str]
    can_decide: bool


class SectionRead(BaseModel):
    title: str
    text: str


class CheckQuestion(BaseModel):
    id: str
    question: str
    options: list[str]


class MyOnboarding(OnboardingDetail):
    """Lo que ve la persona incorporada: su recorrido y la etapa de ahora."""
    attempt: int
    # Lo que falló en la última comprobación
    review: list[SectionRead]
    content: list[SectionRead]
    check: list[CheckQuestion]
