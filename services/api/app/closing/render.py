"""El informe en Markdown, con las siete secciones del BRIEFING. Solo coloca: no calcula ni redacta."""
from app import money
from app.closing.calc import amount_text
from app.closing.catalog import SPAIN, USA, month_name
from app.closing_models import LineResult, Report
from app.money import USD_TO_EUR


def _deviation(line: LineResult) -> str:
    return "—" if line.deviation is None else f"{money.number(line.deviation)} ({money.percent(line.deviation_percent, sign=True)})"


def _table(header: list[str], rows: list[list[str]]) -> str:
    align = ["---"] + ["---:"] * (len(header) - 1)
    return "\n".join("| " + " | ".join(row) + " |" for row in (header, align, *rows))


def markdown(report: Report, version: int) -> str:
    t, by = report.totals, {line.key: line for line in report.lines}
    income = [line for line in report.lines if line.is_income]
    parts = [
        f"# Cierre de {month_name(report.month)}", f"Nexova Solutions · Versión {version}",
        "## 1. Resumen ejecutivo", "\n".join(f"- {line}" for line in report.summary),
        "## 2. Resultado consolidado en EUR",
        _table(["", "Presupuesto", "Real", "Desviación"], [
            [name, money.number(budget), money.number(actual), f"{money.number(actual - budget)} ({money.percent(money.percent_change(budget, actual), sign=True)})"]
            for name, budget, actual in (
                ("Ingresos", t.income_budget, t.income_actual), ("Gastos", t.expense_budget, t.expense_actual),
                ("Resultado", t.result_budget, t.result_actual),
            )
        ]),
        f"Cambio: 1 USD = {money.number(USD_TO_EUR)} EUR."
        + (f" No incluye, ni en el real ni en el presupuesto: {', '.join(by[k].name for k in t.excluded)}." if t.excluded else ""),
        "## 3. Ingresos por línea de negocio",
        _table(["Línea", "Presupuesto", "Real", "Desviación", "Real en EUR"], [
            [line.name, amount_text(line.budget, line.currency),
             "Sin registros" if line.actual is None else amount_text(line.actual, line.currency), _deviation(line),
             "—" if line.actual_eur is None else money.number(line.actual_eur)]
            for line in income
        ]),
        "## 4. Gastos por país",
    ]
    for country in (SPAIN, USA):
        lines = [line for line in report.lines if not line.is_income and line.country == country]
        parts += [f"### {country} ({lines[0].currency})", _table(["Partida", "Presupuesto", "Real", "Desviación"], [
            [line.name, money.number(line.budget), "Sin registros" if line.actual is None else money.number(line.actual), _deviation(line)]
            for line in lines
        ])]
    parts.append("## 5. Desviaciones relevantes")
    if not report.explanations:
        parts.append("Ninguna partida se ha desviado un 5 % o más.")
    for item in report.explanations:
        line = by[item.key]
        parts.append(f"### {line.name}: {money.percent(line.deviation_percent, sign=True)}")
        parts.append(f"**Hipótesis.** {item.hypothesis}" if item.hypothesis else "**Sin explicación.** Los datos disponibles no bastan para proponer una causa.")
        if item.client_involved:
            parts.append("Hay un cliente relevante en esta desviación. Consulta con la persona que revisa el informe.")
        if item.evidence:
            parts.append("\n".join(f"- {e.label}: {e.text}" for e in item.evidence))
    parts += [
        "## 6. Datos faltantes o dudosos", "\n".join(f"- {m}" for m in report.missing) or "Ninguno.",
        "## 7. Anexo de trazabilidad",
        _table(["Cifra", "Registros"], [
            [f"{line.name} ({line.country}), real", ", ".join(line.entry_ids) or "Ninguno"] for line in report.lines
        ] + [
            [f"{line.name} ({line.country}), presupuesto", line.budget_source] for line in report.lines
        ] + [
            [f"{by[item.key].name}: {e.label.lower()}", ", ".join(e.sources)] for item in report.explanations for e in item.evidence
        ]),
        "Los totales de la sección 2 son la suma de estas partidas, pasadas a EUR.",
    ]
    return "\n\n".join(parts) + "\n"
