"""Entrada de datos: proveedores e histórico en CSV, y contratos en PDF.

De cada PDF se separan las cláusulas. Las que llevan datos bancarios o personales se descartan aquí,
antes de guardar nada y antes de que las vea el modelo. De las demás, el modelo extrae los términos y
el código comprueba cada uno contra su cita: lo que no cuadra se marca como dudoso.
"""
import csv
import io
import logging
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, col, delete, select

from app.agent.tools import plain
from app.contract_models import (
    ContractClause,
    ContractTerm,
    DoubtfulRow,
    PricedSupplier,
    PriceRecord,
    SupplierContract,
)
from app.contracts.catalog import Term
from app.sensitive import find_sensitive
from data.pipelines.rfp_intake.document import is_quoted
from data.pipelines.rfp_intake.llm import ask_json

# En DEBUG escribe el texto entero del PDF, con la cuenta y el contacto del proveedor
logging.getLogger("pdfminer").setLevel(logging.WARNING)

SUPPLIER_COLUMNS = ("supplier_id", "name", "country", "category", "currency")
PRICE_COLUMNS = ("supplier_id", "product", "unit", "currency", "month", "unit_price", "monthly_volume")


class IngestError(Exception):
    """El archivo no se puede cargar."""


# --- CSV ------------------------------------------------------------------------------------


def _rows(content: str, columns: tuple[str, ...], name: str):
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if tuple(reader.fieldnames or ()) != columns:
        raise IngestError(f"{name}: las columnas tienen que ser {', '.join(columns)}")
    for line, row in enumerate(reader, 2):  # la 1 es la cabecera
        yield f"{name}, fila {line}", {k: (v or "").strip() for k, v in row.items() if k}


def load_suppliers(session: Session, content: str, name: str = "proveedores.csv") -> int:
    count = 0
    for source, row in _rows(content, SUPPLIER_COLUMNS, name):
        session.merge(PricedSupplier(id=row["supplier_id"], source=source, **{c: row[c] for c in SUPPLIER_COLUMNS[1:]}))
        count += 1
    session.commit()
    return count


def load_prices(session: Session, content: str, name: str = "historico-precios.csv") -> tuple[int, int]:
    """(filas válidas, dudosas). Sustituye al histórico anterior."""
    suppliers = {s.id: s for s in session.exec(select(PricedSupplier)).all()}
    session.exec(delete(PriceRecord))
    session.exec(delete(DoubtfulRow))
    good, doubtful, seen = 0, 0, set()
    for source, row in _rows(content, PRICE_COLUMNS, name):
        problem, price, volume = None, None, None
        supplier = suppliers.get(row["supplier_id"])
        try:
            price, volume = Decimal(row["unit_price"]), int(row["monthly_volume"])
        except (InvalidOperation, ValueError):
            problem = "el precio o el volumen falta o no es un número"
        key = (row["supplier_id"], row["product"], row["month"])
        if supplier is None:
            problem = "el proveedor no está dado de alta"
        elif row["currency"] != supplier.currency:
            problem = f"la moneda no es la del proveedor ({supplier.currency})"
        elif not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", row["month"]):
            problem = "el mes no es AAAA-MM"
        elif key in seen:
            problem = "ese mes está repetido"
        elif problem is None and (not price.is_finite() or price <= 0 or volume < 0):
            problem = "el precio o el volumen no puede ser cero o negativo"
        if problem:
            session.add(DoubtfulRow(source=source, reason=problem))
            doubtful += 1
            continue
        seen.add(key)
        session.add(PriceRecord(
            supplier_id=row["supplier_id"], product=row["product"], unit=row["unit"], currency=row["currency"],
            month=row["month"], unit_price=price, monthly_volume=volume, source=source,
        ))
        good += 1
    session.commit()
    return good, doubtful


# --- PDF → cláusulas ------------------------------------------------------------------------------


class Clause(NamedTuple):
    number: int
    title: str
    page: int
    text: str | None


_HEADING = re.compile(r"^(\d{1,2})\.\s+(\S.{2,120})$")
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.\w+|\+\d[\d .-]{7,}")
_BILLING = re.compile(r"\b(facturacion|billing|datos bancarios|bank details|persona de contacto|contact person)\b")


def _private(title: str, text: str) -> bool:
    return bool(_BILLING.search(plain(f"{title}\n{text}")) or _CONTACT.search(text) or find_sensitive(text))


def read_clauses(pdf: bytes) -> list[Clause]:
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(pdf)) as document:
            pages = [page.extract_text() or "" for page in document.pages]
    except Exception:
        raise IngestError("No se ha podido leer el PDF") from None
    found: list[list] = []
    for page, text in enumerate(pages, 1):
        for line in text.splitlines():
            heading = _HEADING.match(line.strip())
            # Una lista numerada dentro de una cláusula no es otra cláusula
            if heading and int(heading[1]) == len(found) + 1:
                found.append([int(heading[1]), heading[2].strip(), page, []])
            elif found:
                found[-1][3].append(line.strip())
    if not found:
        raise IngestError("El PDF no tiene cláusulas numeradas")
    clauses = []
    for number, title, page, lines in found:
        body = " ".join(line for line in lines if line)
        clauses.append(Clause(number, title, page, None if _private(title, body) else body))
    return clauses


# --- Cláusulas → términos ------------------------------------------------------------------------------

ROLE = "extractor_contratos"
_INSTRUCTIONS = """\
Extraes los términos de un contrato con un proveedor. Está en español o en inglés, con las cláusulas numeradas.
Devuelve {"terms": [...]}, un elemento por término QUE ESTÉ en el contrato. Si uno no está, no lo pongas.
Cada uno: {"kind": ..., "clause": número, "quote": "frase literal de la cláusula, en su idioma", "confident": bool, ...}
- "expiry": "date" (AAAA-MM-DD).
- "notice": "days" de antelación para no renovar; "renews_automatically"; "renewal_months" si lo dice.
- "price_review": "review" = "fixed" (no puede subir), "percent" (tope fijo) o "cpi" (ligada al IPC); \
"max_percent" si hay tope; "days" de antelación con que hay que comunicarla, si lo dice.
- "early_exit": "penalty" = "none", "months" (meses de cuota) o "percent_remaining" (% de las cuotas que quedan); "amount".
- "annual_value": "amount" y "currency".
"confident": false si la redacción es ambigua o has tenido que interpretar."""

REQUIRED = {
    Term.EXPIRY: ("date",), Term.NOTICE: ("days",), Term.PRICE_REVIEW: ("review",),
    Term.EARLY_EXIT: ("penalty",), Term.ANNUAL_VALUE: ("amount", "currency"),
}


class _Extracted(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kind: Term
    clause: int
    quote: str = Field(max_length=1000)
    confident: bool = True
    date: str | None = None
    days: int | None = None
    renews_automatically: bool | None = None
    renewal_months: int | None = None
    review: Literal["fixed", "percent", "cpi"] | None = None
    max_percent: Decimal | None = None
    penalty: Literal["none", "months", "percent_remaining"] | None = None
    amount: Decimal | None = None
    currency: Literal["EUR", "USD"] | None = None


class _Extraction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    terms: list[_Extracted] = Field(max_length=20)


_MONTHS = (
    ("enero", "january"), ("febrero", "february"), ("marzo", "march"), ("abril", "april"), ("mayo", "may"),
    ("junio", "june"), ("julio", "july"), ("agosto", "august"), ("septiembre", "september"),
    ("octubre", "october"), ("noviembre", "november"), ("diciembre", "december"),
)


def _figures(text: str) -> set[Decimal]:
    """Las cifras de una cita, se escriban con punto o con coma."""
    found = set()
    for raw in re.findall(r"\d+(?:[.,]\d+)*", text):
        thousands = re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw)
        digits = re.sub(r"[.,]", "", raw) if thousands else raw.replace(",", ".")
        if digits.count(".") < 2:
            found.add(Decimal(digits))
    return found


def _problem(term: _Extracted, clauses: dict[int, Clause]) -> str | None:
    """Por qué este término no se puede dar por bueno, o None."""
    clause = clauses.get(term.clause)
    if clause is None or clause.text is None or not is_quoted(term.quote, clause.text):
        return "la cita no está en esa cláusula"
    if any(getattr(term, name) is None for name in REQUIRED[term.kind]):
        return "falta parte del término"
    if term.review == "percent" and term.max_percent is None or term.penalty in ("months", "percent_remaining") and term.amount is None:
        return "falta la cifra"
    if term.date is not None:
        try:
            day = date.fromisoformat(term.date)
        except ValueError:
            return "la fecha no es válida"
        written = plain(term.quote)
        month = any(name in written for name in _MONTHS[day.month - 1]) or re.search(rf"\b0?{day.month}[/.-]", written)
        if not month or not {Decimal(day.day), Decimal(day.year)} <= _figures(term.quote.replace("/", " ")):
            return "la fecha no es la de la cita"
    stated = {Decimal(v) for v in (term.days, term.renewal_months, term.max_percent, term.amount) if v is not None}
    if not stated <= _figures(term.quote):
        return "una cifra no está en la cita"
    return None if term.confident else "la redacción es ambigua"


def extract_terms(clauses: list[Clause]) -> list[ContractTerm]:
    """Un término por tipo. Los que no aparecen quedan como `missing`, a la vista."""
    text = "\n\n".join(f"{c.number}. {c.title}\n{c.text}" for c in clauses if c.text is not None)
    extracted = ask_json(ROLE, _INSTRUCTIONS, text, _Extraction).terms
    by_number, terms = {c.number: c for c in clauses}, []
    for kind in Term:
        matches = [t for t in extracted if t.kind is kind]
        if not matches:
            terms.append(ContractTerm(kind=kind.value, status="missing", reason="El contrato no incluye esta cláusula"))
            continue
        term = matches[0]
        problem = "aparece más de una vez" if len(matches) > 1 else _problem(term, by_number)
        clause = by_number.get(term.clause)
        located = clause is not None and clause.text is not None and is_quoted(term.quote, clause.text)
        terms.append(ContractTerm(
            kind=kind.value, status="doubtful" if problem else "ok", reason=problem and f"Dudoso: {problem}",
            clause=clause.number if located else None, page=clause.page if located else None,
            quote=term.quote if located else None,
            value=term.model_dump(mode="json", exclude={"kind", "clause", "quote", "confident"}, exclude_none=True),
        ))
    return terms


def load_contract(session: Session, contract_id: str, supplier_id: str, file_name: str, pdf: bytes) -> list[ContractTerm]:
    """Sustituye la versión anterior de ese contrato."""
    clauses = read_clauses(pdf)
    terms = extract_terms(clauses)
    for model in (ContractClause, ContractTerm):
        session.exec(delete(model).where(col(model.contract_id) == contract_id))
    session.exec(delete(SupplierContract).where(col(SupplierContract.id) == contract_id))
    session.add(SupplierContract(id=contract_id, supplier_id=supplier_id, file_name=file_name))
    session.flush()
    session.add_all(ContractClause(contract_id=contract_id, **c._asdict()) for c in clauses)
    for term in terms:
        term.contract_id = contract_id
        session.add(term)
    session.commit()
    return terms
