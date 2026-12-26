"""Entrada de los tres CSV del cierre. Un registro que no cuadra se marca, no se corrige ni se suma.

Las descripciones no se guardan. El archivo original queda en su carpeta: de ahí se leen los nombres de
clientes, y solo para comprobar que no aparecen en el informe.
"""
import csv
import io
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlmodel import Session, col, delete

from app import database
from app.closing.catalog import BY_KEY, CURRENCY, INCOME
from app.closing_models import BudgetLine, LedgerEntry, OperationMetric

LEDGER = ("entry_id", "date", "country", "business_line", "category", "description", "currency", "amount", "source_ref")
BUDGET = ("month", "country", "business_line", "category", "currency", "amount")
OPERATIONS = ("month", "business_line", "metric", "value")
FILES = {"ledger.csv": LEDGER, "budget.csv": BUDGET, "operations.csv": OPERATIONS}
# «Licencia de reclutador · JobReach Pro · precio unitario 702.00 · cantidad 25»
_PURCHASE = re.compile(r"^(?P<unit>[^·]+)·.*precio unitario (?P<price>\d+(?:\.\d+)?) · cantidad (?P<quantity>\d+(?:\.\d+)?)\s*$")


class IngestError(Exception):
    """El archivo no se puede cargar. No se cambia nada."""


def folder(month: str) -> Path:
    return database.DATA_DIR / "closing" / month


def _rows(name: str, content: str) -> Iterator[tuple[str, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if tuple(reader.fieldnames or ()) != FILES[name]:
        raise IngestError(f"{name}: las columnas tienen que ser {', '.join(FILES[name])}")
    for line, row in enumerate(reader, 2):
        yield f"{name}, fila {line}", {k: (v or "").strip() for k, v in row.items() if k}


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _entry(month: str, source: str, row: dict[str, str], seen: set[str]) -> LedgerEntry:
    key = f"{row['country']}/{row['business_line']}/{row['category']}"
    line, amount = BY_KEY.get(key), _decimal(row["amount"])
    try:
        day = date.fromisoformat(row["date"])
    except ValueError:
        day = None
    doubt = None
    if line is None:
        doubt = "la partida no está en el plan del cierre"
    elif not row["entry_id"] or row["entry_id"] in seen:
        doubt = "el identificador falta o está repetido"
    elif amount is None or amount == 0:
        doubt = "el importe falta o no es un número"
    elif (amount > 0) != line.is_income:
        doubt = "el signo no corresponde a un ingreso o a un gasto"
    elif row["currency"] != CURRENCY[line.country]:
        doubt = "la moneda no es la del país"
    elif day is None or f"{day:%Y-%m}" != month:
        doubt = "la fecha falta o es de otro mes"
    elif not row["source_ref"]:
        doubt = "no tiene documento de origen"
    purchase = _PURCHASE.match(row["description"]) if row["category"] != INCOME else None
    price, quantity = (Decimal(purchase["price"]), Decimal(purchase["quantity"])) if purchase else (None, None)
    if doubt is None and purchase and price * quantity != -amount:
        doubt = "el precio por la cantidad no da el importe"
    seen.add(row["entry_id"])
    return LedgerEntry(
        month=month, entry_id=row["entry_id"][:40] or "(sin id)", day=day, line=line and line.key,
        currency=row["currency"][:10], amount=amount, unit=purchase and purchase["unit"].strip()[:80].lower(),
        unit_price=price, quantity=quantity, source_ref=row["source_ref"][:80], source=source, doubt=doubt,
    )


def load(session: Session, month: str, files: dict[str, str]) -> dict[str, int]:
    """Carga o sustituye los datos de un mes. Los informes que ya existan no cambian."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise IngestError("El mes tiene que ser AAAA-MM")
    if missing := [name for name in FILES if name not in files]:
        raise IngestError(f"Falta {', '.join(missing)}")
    seen: set[str] = set()
    entries = [_entry(month, source, row, seen) for source, row in _rows("ledger.csv", files["ledger.csv"])]
    budget, metrics = [], []
    for source, row in _rows("budget.csv", files["budget.csv"]):
        key, amount = f"{row['country']}/{row['business_line']}/{row['category']}", _decimal(row["amount"])
        line = BY_KEY.get(key)
        # Sin un presupuesto fiable no hay con qué comparar: aquí sí se para
        if line is None or amount is None or amount < 0 or row["month"] != month or row["currency"] != line.currency:
            raise IngestError(f"{source}: la partida, el mes, la moneda o el importe no son válidos")
        budget.append(BudgetLine(month=month, line=key, amount=amount, source=source))
    if len({b.line for b in budget}) != len(budget):
        raise IngestError("budget.csv: hay una partida repetida")
    if absent := [line.name for key, line in BY_KEY.items() if key not in {b.line for b in budget}]:
        raise IngestError(f"budget.csv: falta el presupuesto de {', '.join(absent)}")
    for source, row in _rows("operations.csv", files["operations.csv"]):
        value = _decimal(row["value"])
        if value is not None and row["month"] == month:
            metrics.append(OperationMetric(month=month, business_line=row["business_line"], metric=row["metric"], value=value, source=source))
    for model in (LedgerEntry, BudgetLine, OperationMetric):
        session.exec(delete(model).where(col(model.month) == month))
    session.add_all([*entries, *budget, *metrics])
    session.flush()
    target = folder(month)
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        (target / name).write_text(files[name], encoding="utf-8")
    session.commit()
    return {"entries": len(entries), "doubtful": sum(e.doubt is not None for e in entries)}


def client_names(month: str) -> set[str]:
    """Los clientes que salen en el libro. Ni se guardan ni se le pasan al modelo."""
    path = folder(month) / "ledger.csv"
    if not path.exists():
        return set()
    return {
        parts[1].strip()
        for _, row in _rows("ledger.csv", path.read_text(encoding="utf-8"))
        if row["category"] == INCOME and len(parts := row["description"].split("·")) > 1
    }
