"""Cierre financiero mensual (BRIEFING de financial-close).

De un ingreso no se guarda la descripción: lleva el nombre del cliente. De un gasto de proveedor, solo
su precio unitario y su cantidad. De la nómina, solo importes agregados.
"""
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy import JSON, Column, DateTime, Numeric, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def _when(**kwargs) -> Column:
    return Column(DateTime(timezone=True), **kwargs)


def _amount(**kwargs) -> Column:
    return Column(Numeric(16, 4), **kwargs)


class LedgerEntry(SQLModel, table=True):
    __tablename__ = "ledger_entry"
    __table_args__ = (UniqueConstraint("month", "source", name="uq_ledger_entry_source"),)

    id: int | None = Field(default=None, primary_key=True)
    month: str = Field(max_length=7, index=True)
    entry_id: str = Field(max_length=40)
    day: date | None = None
    line: str | None = Field(default=None, max_length=120, index=True)  # catalog.Line.key
    currency: str = Field(max_length=10)
    amount: Decimal | None = Field(default=None, sa_column=_amount(nullable=True))
    unit: str | None = Field(default=None, max_length=80)
    unit_price: Decimal | None = Field(default=None, sa_column=_amount(nullable=True))
    quantity: Decimal | None = Field(default=None, sa_column=_amount(nullable=True))
    source_ref: str = Field(max_length=80)
    source: str = Field(max_length=80)  # archivo y fila
    # Por qué no se da por válido. No entra en ninguna cifra
    doubt: str | None = Field(default=None, max_length=200)


class BudgetLine(SQLModel, table=True):
    __tablename__ = "budget_line"
    __table_args__ = (UniqueConstraint("month", "line", name="uq_budget_line"),)

    id: int | None = Field(default=None, primary_key=True)
    month: str = Field(max_length=7, index=True)
    line: str = Field(max_length=120)
    amount: Decimal = Field(sa_column=_amount(nullable=False))
    source: str = Field(max_length=80)


class OperationMetric(SQLModel, table=True):
    __tablename__ = "operation_metric"
    __table_args__ = (UniqueConstraint("month", "business_line", "metric", name="uq_operation_metric"),)

    id: int | None = Field(default=None, primary_key=True)
    month: str = Field(max_length=7, index=True)
    business_line: str = Field(max_length=40)
    metric: str = Field(max_length=60)  # termina en _presupuesto o _real
    value: Decimal = Field(sa_column=_amount(nullable=False))
    source: str = Field(max_length=80)


class ReportStatus(StrEnum):
    IN_REVIEW = "in_review"
    REJECTED = "rejected"
    APPROVED = "approved"


class CloseReport(SQLModel, table=True):
    __tablename__ = "close_report"
    __table_args__ = (UniqueConstraint("month", "version", name="uq_close_report_version"),)

    id: int | None = Field(default=None, primary_key=True)
    month: str = Field(max_length=7, index=True)
    version: int = 1
    status: str = Field(default=ReportStatus.IN_REVIEW.value, max_length=20)
    content: dict = Field(sa_column=Column(JSON, nullable=False))  # Report
    markdown: str = Field(sa_column=Column(Text, nullable=False))
    figures_hash: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), sa_column=_when(nullable=False))
    reviewed_by: str | None = Field(default=None, max_length=320)
    reviewed_at: datetime | None = Field(default=None, sa_column=_when(nullable=True))
    comment: str | None = Field(default=None, max_length=1000)
    # Correos a los que ya ha llegado
    delivered_to: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


# --- El informe ------------------------------------------------------------------------------


class LineResult(BaseModel):
    """Una partida: real frente a presupuesto, y los registros de los que sale."""
    key: str
    name: str
    country: str
    currency: str
    is_income: bool
    budget: Decimal
    actual: Decimal | None  # None: no hay registros válidos. No es cero
    deviation: Decimal | None
    deviation_percent: Decimal | None
    relevant: bool
    budget_eur: Decimal
    actual_eur: Decimal | None
    entry_ids: list[str]
    budget_source: str
    # Registros dudosos de esta partida, que no están sumados
    doubtful_ids: list[str] = []


class Totals(BaseModel):
    """En EUR. Las partidas sin registros no están ni en el real ni en el presupuesto."""
    income_budget: Decimal
    income_actual: Decimal
    expense_budget: Decimal
    expense_actual: Decimal
    result_budget: Decimal
    result_actual: Decimal
    excluded: list[str]


class Evidence(BaseModel):
    label: str
    text: str
    sources: list[str]


class Explanation(BaseModel):
    key: str
    # None: los datos no bastan para explicarla, y se dice
    hypothesis: str | None
    evidence: list[Evidence]
    # Se ha quitado el nombre de un cliente
    client_involved: bool = False


class Report(BaseModel):
    month: str
    lines: list[LineResult]
    totals: Totals
    explanations: list[Explanation]
    missing: list[str]
    summary: list[str]


# --- API ------------------------------------------------------------------------------------------


class ReportSummary(BaseModel):
    id: int
    month: str
    version: int
    status: ReportStatus
    created_at: datetime
    comment: str | None


class ReportRead(ReportSummary):
    report: Report
    markdown: str
    reviewed_by: str | None
    can_review: bool
    # Solo para quien revisa
    recipients: list[str]
    delivered_to: list[str]


class CloseOverview(BaseModel):
    reports: list[ReportSummary]
    next_run: datetime
    running: bool
    can_review: bool


class RecordRead(BaseModel):
    """Un registro de origen. Sin descripción: puede llevar el nombre de un cliente."""
    entry_id: str
    day: date | None
    amount: Decimal | None
    currency: str
    unit_price: Decimal | None
    quantity: Decimal | None
    source_ref: str
    source: str
    doubt: str | None


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject"]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def _explained(self) -> "ReviewCreate":
        if self.action == "reject" and not self.comment:
            raise ValueError("Di qué hay que cambiar")
        return self
