"""El modelo de proveedores y contratos, simulado con reglas: extraer términos, elegir a qué
especialista preguntar y buscar una cláusula."""
import json
import re
import unicodedata

_MONTHS = {name: i % 12 + 1 for i, name in enumerate((
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre "
    "january february march april may june july august september october november december"
).split())}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _extract(document: str) -> dict:
    terms = []
    for number, _title, body in re.findall(r"^(\d+)\. (.+)\n(.+)$", document, re.M):
        text = _plain(body)
        numbers = [n for n in re.findall(r"\d+(?:[.,]\d+)*", text)]
        base = {"clause": int(number), "quote": body.strip(), "confident": True}
        days = re.search(r"(\d+) (?:dias|days)", text)
        if found := re.search(r"(?:vence el|expires on) (?:(\d+) de (\w+) de (\d{4})|(\w+) (\d+), (\d{4}))", text):
            day, month, year = (found[1], found[2], found[3]) if found[1] else (found[5], found[4], found[6])
            terms.append({**base, "kind": "expiry", "date": f"{year}-{_MONTHS[month]:02d}-{int(day):02d}"})
        elif re.search(r"renov|renuev|renew", text):
            months = re.search(r"(\d+) meses", text)
            terms.append({**base, "kind": "notice", "days": int(days[1]), "renews_automatically": "automaticamente" in text,
                          "renewal_months": int(months[1]) if months else None})
        elif re.search(r"penal", text):
            kind = "none" if re.search(r"sin penal", text) else "percent_remaining" if "%" in text else "months"
            terms.append({**base, "kind": "early_exit", "penalty": kind, "amount": None if kind == "none" else int(numbers[0])})
        elif re.search(r"valor anual|annual value", text):
            terms.append({**base, "kind": "annual_value", "amount": int(re.sub(r"\D", "", numbers[0])),
                          "currency": "USD" if "usd" in text else "EUR"})
        elif re.search(r"precio es fijo|fixed price", text):
            terms.append({**base, "kind": "price_review", "review": "fixed"})
        elif cap := re.search(r"(\d+) ?%", text):
            terms.append({**base, "kind": "price_review", "review": "cpi" if "cpi" in text or "ipc" in text else "percent",
                          "max_percent": int(cap[1]), "days": int(days[1]) if days else None})
    return {"terms": terms}


_ACTIONS = (
    (r"impacto|cuesta|costara|coste", "prices.impact"),
    (r"alternativ|compar|otros proveedores|mas barat", "prices.compare"),
    (r"antes de tiempo|salir|rescind|penaliz", "contracts.exit"),
    (r"hasta cuando|cancelar|vence|renovar\b|renuev|preaviso", "contracts.deadlines"),
    (r"puede\w* subir|permite|permitid|sub(e|ir)nos", "contracts.increase"),
    (r"ha subido|historic|cuanto pagamos|precio actual", "prices.increase"),
)


def _plan(document: str) -> dict:
    question = _plain(re.search(r"PETICIÓN: (.*)", document)[1])
    if "(nada todavía)" not in document:
        return {"tasks": []}
    suppliers = [m[0] for m in re.findall(r"^(NX-S\d+) · ([^·]+) ·", document, re.M) if _plain(m[1]).strip().split()[0] in question]
    if suppliers and re.search(r"renegoci|resumen|informe", question):
        return {"brief": suppliers[0], "tasks": []}
    percent = re.search(r"(\d+(?:[.,]\d+)?) ?%", question)
    actions = [action for pattern, action in _ACTIONS if re.search(pattern, question)]
    return {"tasks": [
        {"action": action, "supplier_id": supplier, "situation": None,
         "percent": percent[1].replace(",", ".") if percent and action == "contracts.increase" else None}
        for supplier in suppliers for action in actions
    ] or [{"action": "contracts.clause", "supplier_id": s, "percent": None, "situation": question} for s in suppliers]}


def _clause(document: str) -> dict:
    words = {w[:5] for w in re.findall(r"\w{5,}", _plain(re.search(r"SITUACIÓN: (.*)", document)[1]))}
    best = (0, None, None)
    for number, title, body in re.findall(r"^(\d+)\. (.+)\n(.+)$", document, re.M):
        score = len(words & {w[:5] for w in re.findall(r"\w{5,}", _plain(f"{title} {body}"))})
        if score > best[0]:
            best = (score, int(number), body.strip())
    if best[0] < 2:
        return {"covered": False}
    return {"covered": True, "clause": best[1], "quote": best[2], "answer": f"El contrato lo trata así: {best[2]}"}


def respond(system: str, document: str) -> str | None:
    role = re.match(r"AGENTE: (\w+)", system)
    if role is None:
        return None
    if role[1] == "extractor_contratos":
        reply = _extract(document)
    elif role[1] == "especialista_contratos":
        reply = _clause(document)
    elif role[1] == "supervisor_proveedores":
        reply = _plan(document) if "Coordinas a dos especialistas" in system else {
            "conclusion": re.search(r"RESPUESTAS:\n(.*)", document)[1]
        }
    else:
        return None
    return json.dumps(reply, ensure_ascii=False)
