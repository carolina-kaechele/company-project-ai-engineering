"""El documento antes de que lo lea ningún agente: PDF → Markdown y su legibilidad."""
import io
import re
import unicodedata

MAX_PAGES = 60
MAX_CHARS = 60_000


class DocumentError(Exception):
    """El PDF no se puede procesar. El mensaje es para la persona que lo subió."""


def pdf_to_markdown(content: bytes) -> str:
    """MarkItDown. Un PDF escaneado no tiene texto: se dice, en vez de analizar una página vacía."""
    from markitdown import MarkItDown
    from pdfminer.pdfpage import PDFPage

    try:
        if sum(1 for _ in PDFPage.get_pages(io.BytesIO(content), maxpages=MAX_PAGES + 1)) > MAX_PAGES:
            raise DocumentError(f"El PDF tiene más de {MAX_PAGES} páginas")
        text = MarkItDown().convert_stream(io.BytesIO(content), file_extension=".pdf").text_content
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("No se ha podido leer el PDF: puede estar dañado o protegido") from None
    text = text.replace("(cid:127)", "-")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(re.findall(r"\w{2,}", text)) < 20:
        raise DocumentError("El PDF no tiene texto: parece un documento escaneado")
    if len(text) > MAX_CHARS:
        raise DocumentError("El documento es demasiado largo para analizarlo")
    return text


def normalize(text: str) -> str:
    """Para comparar citas: sin tildes, mayúsculas, viñetas ni saltos de línea."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w%$€.,:/@-]+", " ", plain).split())


def is_quoted(quote: str, source: str) -> bool:
    return normalize(quote).strip(" .,:-") in normalize(source)


def numbers(text: str) -> set[str]:
    return {re.sub(r"[.,]", "", n) for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def _syllables(word: str) -> int:
    return max(1, len(re.findall(r"[aeiouyáéíóúü]+", word.lower())))


def readability(text: str) -> dict:
    """Cuánto cuesta leer el documento, y procesarlo.

    Flesch adaptado al español (Szigriszt-Pazos): de 0, muy difícil, a 100, muy fácil. Con
    fórmulas propias en vez de py-readability-metrics, que solo sirve para inglés y descarga
    datos de internet la primera vez."""
    words = re.findall(r"[^\W\d_]+", text)
    # Un título o una fila sin punto final también es una frase
    sentences = [s for s in re.split(r"[.!?]+(?=\s|$)|\n{2,}", text) if re.search(r"[^\W\d_]", s)]
    if not words:
        return {"words": 0, "sentences": 0, "estimated_tokens": 0, "reading_ease": None, "level": None}
    per_word = sum(map(_syllables, words)) / len(words)
    per_sentence = len(words) / max(1, len(sentences))
    ease = round(min(100.0, max(0.0, 206.835 - 62.3 * per_word - per_sentence)), 1)
    return {
        "words": len(words), "sentences": len(sentences),
        "words_per_sentence": round(per_sentence, 1),
        # Lo que ocupa en el contexto de cada agente que lo lee entero
        "estimated_tokens": round(len(text) / 4),
        "reading_ease": ease,
        "level": "fácil" if ease >= 65 else "normal" if ease >= 50 else "difícil",
    }
