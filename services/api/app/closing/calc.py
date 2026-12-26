"""Herramientas de cálculo del cierre. Código, siempre: mismos datos, mismas cifras.

`Ledger` abre la base de datos en solo lectura. Es lo único que el agente tiene de los datos.
"""
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import text
from sqlmodel import Session, col, select

from app import database, money
from app.closing.catalog import BY_KEY, LINES, METRIC_NAMES, RELEVANT, Line
from app.closing_models import BudgetLine, Evidence, LedgerEntry, LineResult, OperationMetric, Totals


def amount_text(amount: Decimal, currency: str) -> str:
    return f"{money.number(amount)} {currency}"


class Ledger:
    def __init__(self, session: Session, month: str):
        self._session, self.month = session, month

    @classmethod
    @contextmanager
    def open(cls, month: str) -> Iterator["Ledger"]:
        """Solo lectura en la propia base de datos: una escritura falla, la intente quien la intente."""
        with Session(database.engine) as session:
            sqlite = session.get_bind().dialect.name == "sqlite"
            session.execute(text("PRAGMA query_only=ON" if sqlite else "SET TRANSACTION READ ONLY"))
            try:
                yield cls(session, month)
            finally:
                session.rollback()
                if sqlite:  # la conexión podría reutilizarse
                    session.execute(text("PRAGMA query_only=OFF"))

    def entries(self, line: str | None = None) -> list[LedgerEntry]:
        query = select(LedgerEntry).where(LedgerEntry.month == self.month).order_by(col(LedgerEntry.id))
        return list(self._session.exec(query.where(LedgerEntry.line == line) if line else query))

    def budget(self) -> dict[str, BudgetLine]:
        return {b.line: b for b in self._session.exec(select(BudgetLine).where(BudgetLine.month == self.month))}

    def metrics(self, business_line: str) -> dict[str, OperationMetric]:
        rows = self._session.exec(select(OperationMetric).where(
            OperationMetric.month == self.month, OperationMetric.business_line == business_line
        ))
        return {row.metric: row for row in rows}

    def has_data(self) -> bool:
        return bool(self.budget())


def deviation(budget: Decimal, actual: Decimal) -> tuple[Decimal, Decimal | None, bool]:
    """(absoluta, en % con un decimal, si es relevante). El umbral se mira sin redondear."""
    difference = actual - budget
    relevant = budget != 0 and abs(difference) * 100 >= RELEVANT * abs(budget)
    return difference, money.percent_change(budget, actual), relevant


def line_results(ledger: Ledger) -> list[LineResult]:
    """Real frente a presupuesto, partida a partida."""
    valid, doubtful = defaultdict(list), defaultdict(list)
    for entry in ledger.entries():
        if entry.line:
            (doubtful if entry.doubt else valid)[entry.line].append(entry)
    budgets, results = ledger.budget(), []
    for line in LINES:
        budget, entries = budgets[line.key], valid[line.key]
        # Los gastos están en negativo en el libro; aquí, como en el presupuesto, en positivo
        actual = sum((e.amount for e in entries), Decimal(0)) * (1 if line.is_income else -1) if entries else None
        difference, percent, relevant = deviation(budget.amount, actual) if entries else (None, None, False)
        results.append(LineResult(
            key=line.key, name=line.name, country=line.country, currency=line.currency, is_income=line.is_income,
            budget=money.cents(budget.amount), actual=None if actual is None else money.cents(actual),
            deviation=None if difference is None else money.cents(difference), deviation_percent=percent, relevant=relevant,
            budget_eur=money.cents(money.to_eur(budget.amount, line.currency)),
            actual_eur=None if actual is None else money.cents(money.to_eur(actual, line.currency)),
            entry_ids=[e.entry_id for e in entries], budget_source=budget.source,
            doubtful_ids=[e.entry_id for e in doubtful[line.key]],
        ))
    return results


def totals(lines: list[LineResult]) -> Totals:
    """Consolidado en EUR. Una partida sin registros se queda fuera de los dos lados: contarla como
    cero haría parecer que se ha ahorrado."""
    known = [line for line in lines if line.actual_eur is not None]

    def add(income: bool, field: str) -> Decimal:
        return sum((getattr(line, field) for line in known if line.is_income is income), Decimal(0))

    income_budget, income_actual = add(True, "budget_eur"), add(True, "actual_eur")
    expense_budget, expense_actual = add(False, "budget_eur"), add(False, "actual_eur")
    return Totals(
        income_budget=income_budget, income_actual=income_actual,
        expense_budget=expense_budget, expense_actual=expense_actual,
        result_budget=income_budget - expense_budget, result_actual=income_actual - expense_actual,
        excluded=[line.key for line in lines if line.actual_eur is None],
    )


# --- Lo que puede explicar una desviación. El agente elige cuál usar -------------------------------


def operations(ledger: Ledger, line: Line) -> list[Evidence]:
    """Los indicadores de esa línea de negocio: cuánto se hizo y a qué precio."""
    found = ledger.metrics(line.business_line)
    evidence = []
    for metric in line.drivers or ():
        planned, real = found.get(f"{metric}_presupuesto"), found.get(f"{metric}_real")
        if planned is None or real is None:
            continue
        change = money.percent_change(planned.value, real.value)
        text_ = f"{money.number(real.value)} frente a {money.number(planned.value)} en presupuesto"
        text_ += " (igual)" if change == 0 else f" ({money.percent(change, sign=True)})" if change is not None else ""
        evidence.append(Evidence(label=METRIC_NAMES[metric].capitalize(), text=text_, sources=[planned.source, real.source]))
    return evidence


def unit_prices(ledger: Ledger, line: Line) -> list[Evidence]:
    """Precio y cantidad facturados por un proveedor, y a qué precio equivale el presupuesto."""
    entries = [e for e in ledger.entries(line.key) if e.doubt is None]
    if not entries or any(e.unit_price is None for e in entries):
        return []
    prices, ids = {e.unit_price for e in entries}, [e.entry_id for e in entries]
    quantity, budget = sum((e.quantity for e in entries), Decimal(0)), ledger.budget()[line.key]
    unit = entries[0].unit
    evidence = [Evidence(label="Cantidad facturada", text=f"{money.number(quantity)} ({unit})", sources=ids)]
    if len(prices) == 1:
        [price] = prices
        planned = budget.amount / quantity
        change = money.percent_change(planned, price)
        evidence += [
            Evidence(label="Precio facturado", text=f"{amount_text(price, line.currency)} por unidad", sources=ids),
            Evidence(
                label="Precio que cabía en el presupuesto",
                text=f"{amount_text(planned, line.currency)} por unidad con esa cantidad ({money.percent(change, sign=True)} hasta el facturado)",
                sources=[budget.source, *ids],
            ),
        ]
    else:
        evidence.append(Evidence(
            label="Precios facturados", text=" y ".join(amount_text(p, line.currency) for p in sorted(prices)), sources=ids,
        ))
    return evidence


def entries_by_size(ledger: Ledger, line: Line) -> list[Evidence]:
    """Los registros más grandes de la partida, por identificador."""
    entries = sorted((e for e in ledger.entries(line.key) if e.doubt is None), key=lambda e: (-abs(e.amount), e.entry_id))
    return [
        Evidence(label=f"Registro {e.entry_id}", text=amount_text(abs(e.amount), line.currency), sources=[e.entry_id])
        for e in entries[:5]
    ]


TOOLS = {"operations": operations, "unit_prices": unit_prices, "entries_by_size": entries_by_size}


def use_tool(ledger: Ledger, name: str, key: str) -> list[Evidence]:
    return TOOLS[name](ledger, BY_KEY[key])
