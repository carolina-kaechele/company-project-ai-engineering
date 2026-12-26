"""El material oficial: docs/onboarding/. Es lo único que el agente puede enseñar o citar.

Una sección marcada con `<!-- solo: departamento -->` solo la ve ese departamento.
"""
import json
import math
import random
import re
from dataclasses import dataclass
from functools import lru_cache

from app.agent.tools import plain
from app.onboarding.catalog import POSITIONS, STAGES, Stage
from data.process.rag import REPO_ROOT

DOCS_DIR = REPO_ROOT / "docs" / "onboarding"
_DOCUMENTS = {
    Stage.COMPANY: "la-empresa", Stage.OPERATIONS: "como-operamos",
    Stage.WAYS_OF_WORKING: "como-trabajamos", Stage.GUIDELINES: "lineamientos",
}
_ONLY = re.compile(r"\s*<!-- solo: ([a-z_, ]+) -->\s*")


@dataclass(frozen=True)
class Section:
    document: str
    title: str
    text: str
    only: tuple[str, ...] = ()


@lru_cache(maxsize=None)
def _document(name: str) -> tuple[str, tuple[Section, ...]]:
    path = DOCS_DIR / ("funciones" if name in POSITIONS else ".") / f"{name}.es.md"
    title, *blocks = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)
    title = title.strip().removeprefix("# ")
    sections = []
    for block in blocks:
        heading, _, body = block.partition("\n")
        only = _ONLY.match(body)
        sections.append(Section(
            title, heading.strip(), _ONLY.sub("", body, count=1).strip(),
            tuple(d.strip() for d in only[1].split(",")) if only else (),
        ))
    return title, tuple(sections)


@lru_cache(maxsize=1)
def _checks() -> dict[str, list[dict]]:
    return json.loads((DOCS_DIR / "comprobaciones.json").read_text(encoding="utf-8"))


def _name(stage: Stage, position: str) -> str:
    return position if stage is Stage.ROLE else _DOCUMENTS[stage]


def content(stage: Stage, position: str) -> tuple[str, list[Section]]:
    """El documento de una etapa, tal y como lo ve alguien de ese puesto."""
    title, sections = _document(_name(stage, position))
    department = POSITIONS[position][1]
    return title, [s for s in sections if not s.only or department in s.only]


def questions(stage: Stage, position: str, attempt: int) -> list[dict]:
    """Las preguntas de un intento. Cada intento usa la otra mitad del banco: nunca se repiten
    las del anterior. Las opciones van mezcladas; el orden no delata la correcta."""
    department = POSITIONS[position][1]
    chosen = [
        q for q in _checks()[_name(stage, position)]
        if q["set"] == "ab"[attempt % 2] and q.get("only", department) == department
    ]
    shuffled = []
    for question in chosen:
        options = list(question["options"])
        random.Random(f"{question['id']}-{attempt}").shuffle(options)
        shuffled.append({"id": question["id"], "question": question["question"], "options": options})
    return shuffled


def grade(stage: Stage, position: str, attempt: int, answers: dict[str, str]) -> tuple[bool, list[str]]:
    """(superada, secciones que repasar). En el banco, la primera opción es la correcta."""
    bank = {q["id"]: q for q in _checks()[_name(stage, position)]}
    asked = [bank[q["id"]] for q in questions(stage, position, attempt)]
    wrong = [q for q in asked if answers.get(q["id"]) != q["options"][0]]
    passed = 1 - len(wrong) / len(asked) >= STAGES[stage].pass_ratio - 1e-9
    return passed, list(dict.fromkeys(q["section"] for q in wrong))


# --- Búsqueda para las dudas --------------------------------------------------------------------

_STOP = set(
    "a al algo ante como con cual cuales cuando cuanto cuanta cuantos cuantas de del desde donde el ella en "
    "entre era es esa ese eso esta este esto hace hacer hacia hay la las le lo los mas me mi mis muy ni no nos o "
    "para pero por porque puede puedo que quien quienes se sea ser si sin sobre son su sus te tengo tiene tu tus "
    "un una uno y ya nexova".split()
)


def stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]+", plain(text)) if len(w) > 1 and w not in _STOP}


def search(question: str, position: str, limit: int = 5) -> list[Section]:
    """Las secciones que mejor encajan, de todo el material de ese puesto. Son unas 35: un índice
    por palabras basta, y si no encuentra nada la duda pasa a una persona."""
    corpus = [section for stage in (*_DOCUMENTS, Stage.ROLE) for section in content(stage, position)[1]]
    indexed = [(s, stems(f"{s.document} {s.title} {s.text}")) for s in corpus]
    query = stems(question)
    weight = {w: math.log(1 + len(corpus) / (1 + sum(w in words for _, words in indexed))) for w in query}
    scored = [(sum(weight[w] for w in query & words), s) for s, words in indexed]
    return [s for score, s in sorted(scored, key=lambda pair: -pair[0])[:limit] if score > 0]
