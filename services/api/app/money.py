"""Cálculos con dinero. Siempre Decimal, y siempre aquí: ningún modelo hace una cuenta."""
from decimal import ROUND_HALF_UP, Decimal

USD_TO_EUR = Decimal("0.92")  # tipo de cambio de referencia de los BRIEFING
CENT = Decimal("0.01")


def cents(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, ROUND_HALF_UP)


def to_eur(amount: Decimal, currency: str) -> Decimal:
    if currency == "EUR":
        return amount
    if currency == "USD":
        return amount * USD_TO_EUR
    raise ValueError(f"Moneda sin tipo de cambio: {currency}")


def percent_change(before: Decimal, after: Decimal) -> Decimal | None:
    """Con un decimal. None si no hay con qué comparar."""
    if before == 0:
        return None
    return ((after - before) / abs(before) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)


def number(value: Decimal) -> str:
    """12345.6 → «12.345,60». Sin decimales si es entero."""
    text = f"{value:,.0f}" if value == value.to_integral() else f"{cents(value):,.2f}"
    return text.translate(str.maketrans(",.-", ".,−"))


def percent(value: Decimal, sign: bool = False) -> str:
    text = f"{value.normalize():{'+' if sign and value else ''}f}".replace(".", ",").replace("-", "−")
    return f"{text} %"
