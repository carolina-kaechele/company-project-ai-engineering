"""El modelo del agente de incorporaciones, simulado con reglas: contesta con la frase de las
secciones que más palabras comparte con la duda, y solo si comparte casi todas."""
import json
import re
import unicodedata

_STOP = set(
    "como con cual cuando cuantos cuantas del donde ella entre esta este hace hacer hay las los mas "
    "para pero por porque puedo que quien ser sin sobre son tengo una uno nexova".split()
)


def _stems(text: str) -> set[str]:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return {w[:5] for w in re.findall(r"[a-z0-9]+", plain) if len(w) > 2 and w not in _STOP}


def respond(system: str, document: str) -> str | None:
    if not system.startswith("AGENTE: asistente_incorporaciones"):
        return None
    question = _stems(re.search(r"DUDA: (.*)", document)[1])
    best = (0.0, None, None)
    for number, title, text in re.findall(r"^\[(\d+)\] (.*)\n((?:(?!^\[\d+\]).*\n?)*)", document, re.M):
        for sentence in re.split(r"(?<=[.])\s+|\n", text.replace("</documento>", "")):
            words = _stems(f"{title} {sentence}")
            score = len(question & words) / max(len(question), 1)
            if len(sentence) > 15 and score > best[0]:
                best = (score, int(number), sentence.strip(" -"))
    covered = best[0] >= 0.75
    return json.dumps({
        "covered": covered, "section": best[1] if covered else None,
        "quote": best[2] if covered else None, "answer": best[2] if covered else None,
    }, ensure_ascii=False)
