"""Genera los tres CSV ficticios del BRIEFING de financial-close y los carga.

Uso (desde services/api):  uv run seed-close            # el último mes completo; el cierre lo hace la API
                           uv run seed-close --now --offline  # y además lo hace ya, con el modelo simulado
                           uv run seed-close --month 2026-11
"""
import argparse
from contextlib import nullcontext
from datetime import date
from decimal import Decimal

from sqlmodel import Session

from app import database
from app.closing import ingest, service
from app.closing.catalog import BY_KEY, INCOME, SPAIN, USA, previous_month

BUDGETS = {
    (SPAIN, "seleccion", INCOME): 300_000, (USA, "soporte", INCOME): 190_000, (SPAIN, "formacion", INCOME): 120_000,
    (SPAIN, "seleccion", "plataforma_busqueda"): 26_000, (SPAIN, "seleccion", "evaluacion_psicometrica"): 11_400,
    (SPAIN, "formacion", "salas_formacion"): 5_040, (SPAIN, "general", "nomina"): 380_000,
    (SPAIN, "general", "alquiler"): 18_000, (SPAIN, "general", "marketing"): 12_000, (SPAIN, "general", "viajes"): 6_000,
    (USA, "soporte", "telefonia"): 2_850, (USA, "general", "nomina"): 95_000, (USA, "general", "alquiler"): 14_000,
}
# Clientes inventados. Están para comprobar que no salen en el informe
_INCOME = {
    (SPAIN, "seleccion"): ("Procesos cerrados", 12_000, [("Grupo Alameda", 8), ("NubeSoft", 7), ("Banco Litoral", 6), ("Tiendas Mirador", 5)]),
    (USA, "soporte"): ("Horas de soporte", 40, [("Brightcart", 1_800), ("Palmetto Finance", 1_400), ("Coralware", 1_000)]),
    (SPAIN, "formacion"): ("Días de formación", 8_000, [("Grupo Alameda", 5), ("Seguros Albufera", 4), ("NubeSoft", 3)]),
}
_PURCHASES = {
    (SPAIN, "seleccion", "plataforma_busqueda"): ("Licencia de reclutador", "JobReach Pro", "702.00", (25, 15)),
    (SPAIN, "seleccion", "evaluacion_psicometrica"): ("Evaluación psicométrica", "AssessPro", "39.52", (180, 120)),
    (SPAIN, "formacion", "salas_formacion"): ("Día de sala", "Espacios Turia", "428.40", (7, 5)),
    (USA, "soporte", "telefonia"): ("Puesto de agente", "VoxCloud Contact", "100.70", (18, 12)),
}
_OTHER = {
    (SPAIN, "general", "nomina"): ("Nómina agregada", (200_000, 120_000, 63_000)),
    (SPAIN, "general", "alquiler"): ("Alquiler de oficina", (12_000, 6_000)),
    (SPAIN, "general", "marketing"): ("Campañas", (7_400, 5_000)),
    (USA, "general", "nomina"): ("Nómina agregada", (60_000, 34_000)),
    (USA, "general", "alquiler"): ("Alquiler de oficina", (9_000, 5_000)),
}
_METRICS = {
    "seleccion": {"procesos_cerrados": (25, 26), "honorario_medio": (12_000, 12_000)},
    "soporte": {"horas_facturadas": (4_750, 4_200), "tarifa_hora": (40, 40)},
    "formacion": {"dias_impartidos": (15, 12), "ingreso_medio_dia": (8_000, 8_000)},
}


def files(month: str) -> dict[str, str]:
    ledger, n = [",".join(ingest.LEDGER)], 0

    def add(country, business_line, category, description, amount):
        nonlocal n
        n += 1
        line = BY_KEY[f"{country}/{business_line}/{category}"]
        ledger.append(f"L-{month.replace('-', '')}-{n:03d},{month}-{(n * 3) % 27 + 1:02d},{country},{business_line},{category},"
                      f"{description},{line.currency},{amount},DOC-{n:04d}")

    for (country, business_line), (what, price, clients) in _INCOME.items():
        for client, quantity in clients:
            add(country, business_line, INCOME, f"{what} · {client}", f"{price * quantity}.00")
    for (country, business_line, category), (unit, supplier, price, quantities) in _PURCHASES.items():
        for quantity in quantities:
            add(country, business_line, category, f"{unit} · {supplier} · precio unitario {price} · cantidad {quantity}",
                -(Decimal(price) * quantity))
    for (country, business_line, category), (what, amounts) in _OTHER.items():
        for i, amount in enumerate(amounts, 1):
            add(country, business_line, category, f"{what} · lote {i}", f"-{amount}.00")
    budget = [",".join(ingest.BUDGET)] + [
        f"{month},{country},{business_line},{category},{BY_KEY[f'{country}/{business_line}/{category}'].currency},{amount}.00"
        for (country, business_line, category), amount in BUDGETS.items()
    ]
    operations = [",".join(ingest.OPERATIONS)] + [
        f"{month},{business_line},{metric}_{side},{value}"
        for business_line, metrics in _METRICS.items() for metric, pair in metrics.items()
        for side, value in zip(("presupuesto", "real"), pair, strict=True)
    ]
    return {name: "\n".join(rows) + "\n" for name, rows in (
        ("ledger.csv", ledger), ("budget.csv", budget), ("operations.csv", operations),
    )}


def run(month: str | None = None) -> str:
    month = month or previous_month(date.today())
    with Session(database.engine) as session:
        counts = ingest.load(session, month, files(month))
    print(f"{month}: {counts['entries']} registros, {counts['doubtful']} dudosos.")
    return month


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--month", help="AAAA-MM. Por defecto, el último mes completo")
    parser.add_argument("--now", action="store_true", help="hace el cierre ya, sin esperar al tercer día hábil")
    parser.add_argument("--offline", action="store_true", help="con el modelo simulado (data/eval)")
    args = parser.parse_args()
    from data.eval.offline_backend import offline

    database.create_db_and_tables()
    month = run(args.month)
    if args.now:
        with offline() if args.offline else nullcontext():
            print(service.generate(month).markdown)


if __name__ == "__main__":
    main()
