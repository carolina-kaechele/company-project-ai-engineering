"""Sustituto sin red del modelo para el flujo de RFP (data/pipelines/rfp_intake).

Contesta con reglas de palabras a cada agente, a partir del texto que recibe. Sirve para ver
el flujo entero en los tests, en el navegador y en las evidencias; NO dice nada de lo bien que
clasifica o redacta el modelo de verdad.
"""
import json
import re

_ASKS = re.compile(r"request for proposal|solicitud de propuesta|proposal for us|necesitamos|we need|buscamos", re.I)
_SERVICES = {
    "seleccion": re.compile(r"b[uú]squeda ejecutiva|headhunting|shortlist|cubrir posiciones", re.I),
    "capacitacion": re.compile(r"formaci[oó]n|training", re.I),
    "soporte": re.compile(r"support agents|agentes de soporte|slow support|outsourcing", re.I),
}
_MONTHS = {"january": 1, "august": 8, "september": 9, "october": 10}
_ASPECTS = {
    "seleccion": "Búsqueda y selección", "capacitacion": "Programa de formación", "soporte": "Equipo de soporte",
}
_QUESTIONS = {
    "seleccion": ["¿Qué salario tienen las posiciones?"],
    "capacitacion": ["¿La formación es presencial u online?"],
    "soporte": ["¿En qué idiomas hay que atender?"],
}


def _document(user: str) -> str:
    return user.split("<documento>\n", 1)[1].rsplit("\n</documento>", 1)[0]


def _lines(text: str) -> list[str]:
    """Párrafos del PDF en una línea, sin viñetas."""
    return [" ".join(p.split()).lstrip("- ") for p in re.split(r"\n\n|\n(?=- )", text) if p.strip()]


def _services(text: str) -> list[str]:
    return [name for name, pattern in _SERVICES.items() if pattern.search(text)]


def _classify(text: str) -> dict:
    sells = re.search(r"\bdemo\b|introduce \w+, our", text)
    if _ASKS.search(text) and _services(text) and not sells:
        return {"is_rfp": True, "reason": "Un cliente pide una propuesta de servicios de Nexova"}
    return {"is_rfp": False, "reason": "Quien escribe ofrece un producto a Nexova: no pide una propuesta"}


def _metadata(text: str) -> dict:
    name = re.search(r"Issuing Organization: (.+)|We're (\w+)", text)
    due = re.search(r"Due Date: (\w+) (\d+), (\d{4})", text) or re.search(r"by (\w+) (\d+)", text)
    hq = "Spain" if re.search(r"Madrid|Valencia|Barcelona|España", text) else "Miami" if "Miami" in text else None
    return {
        "client_name": next(g for g in name.groups() if g).strip() if name else None,
        "client_hq": hq, "services_requested": _services(text),
        "scope": next((line for line in _lines(text) if any(p.search(line) for p in _SERVICES.values()) and re.search(r"\d", line)), None),
        "deadline": f"{due[3] if len(due.groups()) > 2 else 2026}-{_MONTHS.get(due[1].lower(), 1):02d}-{int(due[2]):02d}" if due else None,
        "budget_range": None,
    }


def _orchestrate(text: str) -> dict:
    found = {name: [line for line in _lines(text) if _SERVICES[name].search(line)][:6] for name in _services(text)}
    return {"subtasks": [{"department_id": n, "excerpts": e} for n, e in found.items() if e], "not_covered": []}


def _work(department: str, text: str) -> dict:
    extracts = [line[2:] for line in text.split("EXTRACTOS:\n", 1)[1].splitlines() if line.startswith("- ")]
    return {
        "key_aspects": [{"aspect": f"{_ASPECTS[department]}: {line}"[:600], "evidence": line} for line in extracts],
        "requests": [f"Preparar la parte de {_ASPECTS[department].lower()} de la propuesta"],
        "open_questions": _QUESTIONS[department],
    }


_DRAFTS = {
    "seleccion": (
        "Nexova se encarga de la búsqueda de principio a fin. Definimos el perfil con usted, buscamos candidatos "
        "y le presentamos una terna. Una persona de nuestro equipo le acompaña en cada entrevista.\n\n{aspects}\n\n"
        "Los puestos se cubren en 30 días hábiles desde la firma. La tarifa es el 22% del salario anual bruto. "
        "Todo el trabajo tiene la garantía de satisfacción de Nexova a 90 días.",
        {"time_to_close_business_days": 30},
    ),
    "capacitacion": (
        "Diseñamos el programa a la medida de su equipo. Cada módulo une teoría breve y casos de su día a día. "
        "Al final de cada etapa medimos lo aprendido.\n\n{aspects}\n\n"
        "El programa empieza cuando los nuevos puestos están cubiertos. "
        "Todo el trabajo tiene la garantía de satisfacción de Nexova a 90 días.",
        {"training_start_business_day": 40},
    ),
    "soporte": (
        "Ponemos en marcha un equipo propio para su marca. Nosotros contratamos, formamos y dirigimos a los "
        "agentes. Usted recibe un informe cada mes.\n\n{aspects}\n\n{sla}"
        "Todo el trabajo tiene la garantía de satisfacción de Nexova a 90 días.",
        {"agents": 12},
    ),
}


def _draft(department: str, text: str) -> dict:
    """El de soporte olvida el SLA la primera vez, para que se vea el ciclo de corrección."""
    content, commitments = _DRAFTS[department]
    asked = text.split("CAMBIOS QUE PIDE EL RESPONSABLE:")[-1]
    corrected = "SLA de respuesta de 24 horas" in asked
    commitments = dict(commitments)
    if start := re.search(r"antes del día hábil (\d+)", asked):
        commitments["training_start_business_day"] = int(start[1])
    known = text.split("PENDIENTE DE PREGUNTAR:")[0]
    aspects = "\n".join(f"- {a.strip()}" for a in re.findall(r"^- [^:\n]+: (.+?) \(«", known, re.M) if len(a.split()) < 30)
    hq = re.search(r'"client_hq":"(\w+)"', text)
    draft = {
        "content": re.sub(r"\n{3,}", "\n\n", content.format(
            aspects=aspects, sla="Respondemos con un SLA de respuesta de 24 horas. " if corrected else ""
        )),
        "currency": {"Spain": "EUR", "Miami": "USD"}.get(hq[1]) if hq else None,
        "to_confirm": ["Precio en la moneda del cliente"], **commitments,
    }
    if corrected:
        draft["response_sla_hours"] = 24
    return draft


def respond(system: str, user: str) -> str | None:
    """La respuesta en JSON, o None si no es un agente de este flujo."""
    match = re.match(r"AGENTE: (.+)", system)
    if match is None:
        return None
    role, text = match[1], _document(user)
    if role == "clasificador":
        return json.dumps(_classify(text))
    if role == "extractor de metadatos":
        return json.dumps(_metadata(text))
    if role == "orquestador":
        return json.dumps(_orchestrate(text))
    if role.startswith("analista de "):
        return json.dumps(_work(role.removeprefix("analista de "), text))
    if role.startswith("redactor de "):
        return json.dumps(_draft(role.removeprefix("redactor de "), text))
    if role == "evaluador de pertinencia":
        return json.dumps({"missing": []})
    # El sintetizador falla a propósito: así se ve el resumen de plantilla
    raise ConnectionError(f"sin red: {role}")
