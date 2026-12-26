"""Quita de un texto lo que hable de candidatos o de clientes de Nexova (restricción del BRIEFING)."""
import re

from sqlmodel import Session, select

from app.rfp_models import Rfp

# El nombre de una categoría de proveedor, no un candidato
_CATEGORY = re.compile(r"(plataforma\w* de )?(búsqueda|busqueda) de candidatos", re.I)
_WHO = r"(?:client[ea]s?|candidat[oa]s?|candidates?|customers?|clients?)"
_PHRASE = re.compile(
    rf"[,;]?\s*(?:\b(?:y|e|que|para|por|de|del|al?|con|sobre|como|menciona\w*|incluy\w+|diles?|añad\w+|and|for|that|with|mention\w*)\s+)*"
    rf"(?:\b(?:nuestr[oa]s?|el|la|los|las|un|una|our|the)\s+)*\b{_WHO}\b[^.;?!\n]*", re.I,
)


def scrub(session: Session, text: str) -> tuple[str, bool]:
    """(texto limpio, si se ha quitado algo)."""
    kept = _CATEGORY.sub(lambda m: m[0].replace("andidat", "andid\u0000t"), text)
    clean = _PHRASE.sub("", kept)
    for name in session.exec(select(Rfp.client_name).distinct()):
        # «Vantex Retail Group, S.A.» también se escribe «Vantex»
        for form in {name, name.split(",")[0], name.split()[0]} if name else ():
            if len(form) > 3:
                clean = re.sub(rf"\b{re.escape(form)}\b[^.;?!\n]*", "", clean, flags=re.I)
    excluded = clean != kept
    clean = re.sub(r"\s+([.;?!])", r"\1", re.sub(r"[ \t]{2,}", " ", clean)).replace("\u0000", "a").strip(" .,;\n")
    if text.rstrip().endswith((".", "?", "!")) and clean and clean[-1].isalnum():
        clean += text.rstrip()[-1]
    return clean, excluded
