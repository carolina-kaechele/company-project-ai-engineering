"""Datos que nunca se guardan, no llegan a un modelo y no salen en un mensaje: documentos de
identidad, cuentas bancarias y salarios. Lo comparten los agentes que tratan con personas,
proveedores o cuentas."""
import re

from app.agent.tools import plain

_PATTERNS = {
    "identity_document": r"\b\d{8}[ -]?[a-z]\b|\b[xyz][ -]?\d{7}[ -]?[a-z]\b|\b\d{3}-\d{2}-\d{4}\b|\b[a-z]{2,3}\d{6}[a-z]?\b",
    "bank_account": r"\b[a-z]{2}\d{2}(?:[ -]?[a-z0-9]{4}){3,7}(?:[ -]?[a-z0-9]{1,3})?\b|\b(?:\d[ -]?){12,}\b",
    # Preguntar por la nómina se puede; escribir cuánto se cobra, no
    "salary": r"\b(salari|sueldo|nomina|retribuc|cobr|gan[oa]\b|salary)\w*[^.\n]{0,40}?\b\d{1,3}(?:[.,]?\d{3})+\b"
              r"|\b\d{1,3}(?:[.,]?\d{3})+\b[^.\n]{0,25}\b(salari|sueldo|brut[oa]s?|net[oa]s?|salary)\w*",
}


def find_sensitive(text: str) -> str | None:
    """Qué tipo de dato sensible contiene, o None."""
    clean = plain(text)
    return next((name for name, pattern in _PATTERNS.items() if re.search(pattern, clean)), None)
