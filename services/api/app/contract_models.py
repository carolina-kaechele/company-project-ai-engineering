"""Proveedores, precios y contratos (BRIEFING de supplier-contracts).

La cláusula de facturación, con su cuenta y su persona de contacto, no se guarda.
"""
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import JSON, Column, DateTime, Numeric, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.contracts.catalog import Term, Verdict


def _when(**kwargs) -> Column:
    return Column(DateTime(timezone=True), **kwargs)


def _now() -> datetime:
    return datetime.now(UTC)


class PricedSupplier(SQLModel, table=True):
    __tablename__ = "priced_supplier"

    id: str = Field(primary_key=True, max_length=20)
    name: str = Field(max_length=120)
    country: str = Field(max_length=40)
    category: str = Field(max_length=80)
    currency: str = Field(max_length=3)
    source: str = Field(max_length=120)


class PriceRecord(SQLModel, table=True):
    __tablename__ = "price_record"
    __table_args__ = (UniqueConstraint("supplier_id", "product", "month", name="uq_price_record_month"),)

    id: int | None = Field(default=None, primary_key=True)
    supplier_id: str = Field(foreign_key="priced_supplier.id", index=True, ondelete="CASCADE")
    product: str = Field(max_length=120)
    unit: str = Field(max_length=40)
    currency: str = Field(max_length=3)
    month: str = Field(max_length=7)  # AAAA-MM
    unit_price: Decimal = Field(sa_column=Column(Numeric(12, 4), nullable=False))
    monthly_volume: int
    source: str = Field(max_length=120)  # archivo y fila


class DoubtfulRow(SQLModel, table=True):
    """Filas del histórico que no se han podido usar. Se enseñan; no entran en ningún cálculo."""

    __tablename__ = "price_doubtful_row"

    id: int | None = Field(default=None, primary_key=True)
    source: str = Field(max_length=120)
    reason: str = Field(max_length=200)


class SupplierContract(SQLModel, table=True):
    __tablename__ = "supplier_contract"

    id: str = Field(primary_key=True, max_length=20)
    supplier_id: str = Field(foreign_key="priced_supplier.id", unique=True, ondelete="CASCADE")
    file_name: str = Field(max_length=120)
    loaded_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


class ContractClause(SQLModel, table=True):
    __tablename__ = "contract_clause"

    id: int | None = Field(default=None, primary_key=True)
    contract_id: str = Field(foreign_key="supplier_contract.id", index=True, ondelete="CASCADE")
    number: int
    page: int
    title: str = Field(max_length=200)
    # None: contiene datos bancarios o personales, y no se ha guardado
    text: str | None = Field(default=None, sa_column=Column(Text))


class ContractTerm(SQLModel, table=True):
    __tablename__ = "contract_term"
    __table_args__ = (UniqueConstraint("contract_id", "kind", name="uq_contract_term_kind"),)

    id: int | None = Field(default=None, primary_key=True)
    contract_id: str = Field(foreign_key="supplier_contract.id", index=True, ondelete="CASCADE")
    kind: str = Field(max_length=20)
    status: str = Field(max_length=10)  # ok, doubtful o missing
    value: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    clause: int | None = None
    page: int | None = None
    quote: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=300)


class SupplierAlert(SQLModel, table=True):
    __tablename__ = "supplier_alert"

    key: str = Field(primary_key=True, max_length=120)  # impide avisar dos veces de lo mismo
    supplier_id: str = Field(foreign_key="priced_supplier.id", index=True, ondelete="CASCADE")
    kind: str = Field(max_length=20)  # increase, expiry o notice
    message: str = Field(max_length=600)
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


class SupplierMessage(SQLModel, table=True):
    """Un borrador para un proveedor. La aplicación no lo envía: lo deja aprobado para copiar."""

    __tablename__ = "supplier_message"

    id: int | None = Field(default=None, primary_key=True)
    supplier_id: str = Field(foreign_key="priced_supplier.id", index=True, ondelete="CASCADE")
    body: str = Field(max_length=4000)
    status: str = Field(default="pending", max_length=10)  # pending, approved o rejected
    # Correos de quienes tienen que aprobar, y de quienes ya lo han hecho
    approvers: list[str] = Field(sa_column=Column(JSON, nullable=False))
    approved_by: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    comment: str | None = Field(default=None, max_length=1000)
    excluded: bool = False  # se quitó algo sobre candidatos o clientes
    created_at: datetime = Field(default_factory=_now, sa_column=_when(nullable=False))


# --- Contratos de entrada y salida de los especialistas --------------------------------------


class Task(BaseModel):
    """Lo que el supervisor le pide a un especialista."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal[
        "prices.history", "prices.increase", "prices.impact", "prices.compare",
        "contracts.increase", "contracts.deadlines", "contracts.exit", "contracts.clause",
    ]
    supplier_id: str
    # Solo contracts.increase: la subida que se plantea. Sin ella, la última que haya
    percent: Decimal | None = None
    # Solo contracts.clause
    situation: str | None = None


class Figure(BaseModel):
    label: str
    value: Decimal
    unit: str
    text: str
    # Filas, cláusulas o datos de referencia de los que sale
    sources: list[str]


class ClauseRef(BaseModel):
    contract_id: str
    clause: int
    page: int
    quote: str


class Finding(BaseModel):
    """Lo que devuelve un especialista. `text` solo usa cifras que están en `figures` o en `clauses`."""
    agent: Literal["prices", "contracts"]
    action: str
    supplier_id: str
    text: str
    verdict: Verdict | None = None
    figures: list[Figure] = []
    clauses: list[ClauseRef] = []
    # Lo que no consta. Nunca se supone
    missing: list[str] = []


# --- API -------------------------------------------------------------------------------------


class SupplierSummary(BaseModel):
    id: str
    name: str
    country: str
    category: str
    price: str | None
    change: str | None
    verdict: Verdict | None
    contract_id: str | None
    expires_on: date | None
    cancel_before: date | None


class TermRead(BaseModel):
    kind: Term
    name: str
    status: str
    clause: int | None
    page: int | None
    quote: str | None
    reason: str | None


class AlertRead(BaseModel):
    supplier_id: str
    supplier_name: str
    kind: str
    message: str
    created_at: datetime


class Overview(BaseModel):
    suppliers: list[SupplierSummary]
    alerts: list[AlertRead]
    doubtful_rows: list[str]


class MessageRead(BaseModel):
    id: int
    supplier_id: str
    body: str
    status: str
    approvers: list[str]
    approved_by: list[str]
    comment: str | None
    excluded: bool
    can_decide: bool
    created_at: datetime


class SupplierDetail(SupplierSummary):
    history: list[Figure]
    terms: list[TermRead]
    review: list[Finding]
    messages: list[MessageRead]


class QuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class Answer(BaseModel):
    text: str
    findings: list[Finding]
    brief: "Brief | None" = None
    excluded: bool = False


class Brief(BaseModel):
    supplier_id: str
    supplier_name: str
    recommendation: str
    findings: list[Finding]


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    extra: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class MessageDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject"]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
