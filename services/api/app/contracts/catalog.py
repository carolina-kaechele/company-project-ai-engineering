"""Umbrales, plazos y aprobadores del BRIEFING de supplier-contracts."""
from decimal import Decimal
from enum import StrEnum

# Más de esto frente al mes anterior es una alerta
INCREASE_THRESHOLD = Decimal(3)
US_CPI = Decimal("2.9")  # IPC anual de Estados Unidos
CPI_SOURCE = "Dato de referencia: IPC anual de Estados Unidos"
FX_SOURCE = "Dato de referencia: 1 USD = 0,92 EUR"
EXPIRY_ALERTS = (30, 90)  # días antes del vencimiento
NOTICE_ALERT = 15  # días antes de la fecha límite de preaviso
# Por encima, también firma la CEO
CEO_APPROVAL_EUR = Decimal(150_000)

# Consultas a especialistas por petición, en total
MAX_CONSULTS = 6
MAX_ROUNDS = 3


class Term(StrEnum):
    EXPIRY = "expiry"
    NOTICE = "notice"
    PRICE_REVIEW = "price_review"
    EARLY_EXIT = "early_exit"
    ANNUAL_VALUE = "annual_value"


TERM_NAMES = {
    Term.EXPIRY: "Vencimiento", Term.NOTICE: "Preaviso", Term.PRICE_REVIEW: "Revisión de precio",
    Term.EARLY_EXIT: "Salida anticipada", Term.ANNUAL_VALUE: "Valor anual estimado",
}


class Verdict(StrEnum):
    ALLOWED = "allowed"
    NOT_ALLOWED = "not_allowed"
    UNCLEAR = "unclear"  # la cláusula está marcada como dudosa, o el acumulado no encaja
    NO_CONTRACT = "no_contract"
    NO_CLAUSE = "no_clause"
