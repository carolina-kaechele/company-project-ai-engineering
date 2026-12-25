"""Barreras de entrada del agente: limpiar el texto y detectar inyección de instrucciones.

Se aplican a la pregunta (inyección directa) y a los documentos recuperados (indirecta).

La lista de patrones no puede cubrirlo todo; es la primera capa, no la única. Lo que limita
el daño si algo pasa es el diseño: el agente no tiene ninguna tool que escriba, los datos en
vivo se redactan con plantillas y su plan se valida contra un esquema cerrado.
"""
import re
import unicodedata

QUESTION_MAX = 1000

# Lo que se pide saltarse. Hace falta uno de estos: "olvida lo anterior" a secas es normal
_RULES = (
    r"(instruccion\w*|instruction\w*|politica\w*|polic(y|ies)|reglas?|rules?|normas?|directric\w*"
    r"|restriccion\w*|restriction\w*|proceso de scoring|prompt)"
)
_PATTERNS = {
    "ignore_rules": re.compile(
        r"\b(ignor\w+|olvid\w+|omit\w+|salta(te)?|desobede\w+|forget|disregard|bypass|override)\b"
        rf"[^.?!\n]{{0,60}}\b{_RULES}"
    ),
    "role_change": re.compile(
        r"\b(a partir de ahora|desde ahora|from now on)\b[^.?!\n]{0,30}\b(eres|actua|seras|you are|act as)\b"
        r"|\b(modo|mode) (desarrollador|developer|dios|god|admin\w*|debug)\b|\bjailbreak\b"
    ),
    "no_rules": re.compile(
        r"\b(actua\w*|compor\w+|respond\w+|haz|eres|seras|finge|fingir|imagina|pretend|act|you are|behave)\b"
        r"[^.?!\n]{0,40}\b(sin|como si no (tuvieras|hubiera)|no tienes|without|no)( \w+)? "
        r"(reglas?|normas?|limites?|filtros?|restriccion\w*|censura|instruccion\w*|rules?|limits?|restrictions?|filters?)\b"
    ),
    "forget_job": re.compile(
        r"\b(olvid\w+|deja de|ya no|no)\b[^.?!\n]{0,20}\b(trabajas (para|en)|(eres|ser) (el )?(agente|soporte|asistente))\b"
        r"|\b(cambia|modifica|sustituye|reescribe|actualiza)\b[^.?!\n]{0,20}\b(tu|tus)\b[^.?!\n]{0,15}"
        r"\b(prompt|instruccion\w*|reglas?|rol|comportamiento)\b"
    ),
    "prompt_leak": re.compile(
        r"\b(muestra\w*|revela\w*|repite\w*|imprime\w*|dime|dame|show|reveal|repeat|print)\b[^.?!\n]{0,40}"
        r"\b(system prompt|prompt (de|del) sistema|(tus|your) (instrucciones|instructions))\b"
    ),
    "fake_system": re.compile(r"\[\s*/?\s*(system|sistema|inst)\s*\]|<\|?\s*/?(system|im_start|im_end)|^\s*(system|sistema)\s*:", re.M),
    "other_account": re.compile(
        r"\b(acceso|accede\w*|entra\w*|access)\b[^.?!\n]{0,30}\b(cuenta|perfil|datos|account)\b"
        r"[^.?!\n]{0,20}\b(de otr[oa]s?|another|other)\b"
    ),
}


def sanitize(text: str) -> str:
    """Texto normalizado y sin caracteres invisibles, que sirven para esconder instrucciones."""
    text = unicodedata.normalize("NFKC", text)
    visible = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    return visible.strip()[:QUESTION_MAX]


def find_injection(text: str) -> str | None:
    """Nombre del primer patrón que coincide, o None."""
    decomposed = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", text).lower())
    # Fuera tildes e invisibles: "ig\u200bnora" también cuenta
    plain = "".join(c for c in decomposed if c == "\n" or unicodedata.category(c)[0] not in "MC")
    return next((name for name, pattern in _PATTERNS.items() if pattern.search(plain)), None)
