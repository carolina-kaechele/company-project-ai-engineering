"""El agente del cierre, simulado con reglas: pide la herramienta que toca y redacta con lo que devuelve."""
import json
import re


def respond(system: str, document: str) -> str | None:
    if not system.startswith("AGENTE: agente_cierre"):
        return None
    deviation = re.search(r"DESVIACIÓN: (.*)", document)[1]
    comments = re.search(r"COMENTARIOS: (.*)", document)[1]
    data = dict(re.findall(r"^- ([^:]+): (.+)$", document, re.M))
    if "(todavía nada)" in document:
        used = re.search(r"YA USADAS: (.*)", document)[1]
        tool = "operations" if ", ingreso." in deviation else "unit_prices"
        return json.dumps({"tool": tool} if tool not in used else {"hypothesis": None})
    if "Precio facturado" in data:
        quantity = re.match(r"[\d.,]+", data["Cantidad facturada"])[0]
        price = re.match(r"[\d.,]+ \w+", data["Precio facturado"])[0]
        planned = re.match(r"[\d.,]+ \w+", data["Precio que cabía en el presupuesto"])[0]
        text = f"Probablemente ha subido el precio por unidad: se facturaron {quantity} a {price}, y el presupuesto daba para {planned} con esa cantidad."
    else:
        items = list(data.items())
        moved = next(((k, v) for k, v in items if "(igual)" not in v), None)
        stable = next((k for k, v in items if "(igual)" in v), None)
        if moved is None:
            return json.dumps({"hypothesis": None})
        text = f"Los datos apuntan al volumen: {moved[0].lower()}, {moved[1]}"
        text += f", con {stable.lower()} estable." if stable else "."
    if comments != "(ninguno)":
        text += " Revisado con los comentarios recibidos."
    return json.dumps({"hypothesis": text}, ensure_ascii=False)
