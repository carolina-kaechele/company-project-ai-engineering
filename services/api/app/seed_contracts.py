"""Genera los datos ficticios del BRIEFING de supplier-contracts y los carga.

Uso (desde services/api):  uv run seed-contracts            # el modelo lee los contratos
                           uv run seed-contracts --offline  # con el modelo simulado

Escribe dos CSV y cuatro PDF en services/api/data/contracts/ (fuera de git). Las fechas son relativas
a hoy: cada carga sustituye a la anterior.
"""
import argparse
from contextlib import nullcontext
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from sqlmodel import Session, delete

from app import database
from app.contract_models import SupplierAlert
from app.contracts import ingest, service

SUPPLIERS = """\
supplier_id,name,country,category,currency
NX-S01,JobReach Pro,España,Plataforma de búsqueda de candidatos,EUR
NX-S02,TalentPool Network,España,Plataforma de búsqueda de candidatos,EUR
NX-S03,AssessPro,España,Evaluación psicométrica,EUR
NX-S04,MindMetrics,España,Evaluación psicométrica,EUR
NX-S05,VoxCloud Contact,Estados Unidos,Telefonía para soporte,USD
NX-S06,RingStack,Estados Unidos,Telefonía para soporte,USD
NX-S07,Espacios Turia,España,Salas de formación,EUR
NX-S08,Miami Training Rooms,Estados Unidos,Salas de formación,USD
"""
# producto, unidad, moneda, precio base, volumen al mes, variación del último mes en %
PRICES = {
    "NX-S01": ("Licencia de reclutador", "licencia/mes", "EUR", "650", 40, 8),
    "NX-S02": ("Licencia de reclutador", "licencia/mes", "EUR", "610", 0, 0),
    "NX-S03": ("Evaluación psicométrica", "evaluación", "EUR", "38", 300, 4),
    "NX-S04": ("Evaluación psicométrica", "evaluación", "EUR", "35", 0, 0),
    "NX-S05": ("Agent seat", "puesto/mes", "USD", "95", 30, 6),
    "NX-S06": ("Agent seat", "puesto/mes", "USD", "89", 0, 0),
    "NX-S07": ("Sala de formación", "día", "EUR", "420", 12, 2),
    "NX-S08": ("Training room", "día", "USD", "480", 4, 0),
}
# Los dos que varían hasta un ±1 % al mes. El undécimo mes vuelven al precio base
_DRIFT = {"NX-S03", "NX-S07"}
_WAVE = ("0", "0.5", "0", "-0.5", "0", "0.8", "0.3", "0", "-0.6", "-0.2", "0")

_MONTHS_ES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
_BILLING_ES = ("Facturación y contacto", "Los pagos se hacen por transferencia a la cuenta {iban}. Persona de contacto: {person}, {email}, teléfono {phone}.")


def _es(day: date) -> str:
    return f"{day.day} de {_MONTHS_ES[day.month - 1]} de {day.year}"


def contracts(today: date) -> list[tuple[str, str, str, list[tuple[str, str]]]]:
    """(contrato, proveedor, archivo, cláusulas). Cuentas y contactos, inventados: están para
    comprobar que el sistema no los propaga."""
    end = {n: today + timedelta(days=n) for n in (80, 240, 400, 25)}

    def billing(iban, person, email, phone):
        return _BILLING_ES[0], _BILLING_ES[1].format(iban=iban, person=person, email=email, phone=phone)

    return [
        ("CT-NX-01", "NX-S01", "CT-NX-01-jobreach-pro.pdf", [
            ("Objeto", "JobReach Pro da acceso a su plataforma de búsqueda de candidatos a los consultores de Nexova Solutions."),
            ("Vigencia", f"Este contrato vence el {_es(end[80])}."),
            ("Renovación y preaviso", "El contrato se renueva automáticamente por periodos de 12 meses, salvo que una de las partes avise por escrito con 60 días de antelación al vencimiento."),
            ("Revisión de precio", "El proveedor puede revisar el precio una vez al año, como máximo un 3 %, y debe comunicarlo con 60 días de antelación."),
            ("Rescisión anticipada", "El cliente puede rescindir el contrato antes de su vencimiento pagando una penalización equivalente a 3 meses de cuota."),
            ("Valor del contrato", "El valor anual estimado de este contrato es de 312.000 EUR."),
            billing("ES91 2100 0418 4502 0005 1332", "Marta Quiroga", "marta.quiroga@jobreach.example", "+34 600 111 222"),
        ]),
        ("CT-NX-02", "NX-S03", "CT-NX-02-assesspro.pdf", [
            ("Objeto", "AssessPro presta a Nexova Solutions un servicio de evaluaciones psicométricas en línea."),
            ("Vigencia", f"Este contrato vence el {_es(end[240])}."),
            ("No renovación", "La parte que no quiera renovar debe avisar por escrito 30 días antes del vencimiento."),
            ("Revisión de precio", "El precio se puede revisar una vez al año, como máximo un 5 %."),
            ("Valor del contrato", "El valor anual estimado de este contrato es de 136.800 EUR."),
            billing("ES79 2100 0813 6101 2345 6789", "Pablo Iriarte", "pablo.iriarte@assesspro.example", "+34 600 333 444"),
        ]),
        ("CT-NX-03", "NX-S05", "CT-NX-03-voxcloud-contact.pdf", [
            ("Scope", "VoxCloud Contact provides Nexova Solutions with cloud telephony seats for its support agents."),
            ("Term", f"This agreement expires on {end[400]:%B} {end[400].day}, {end[400].year}."),
            ("Non-renewal", "Either party may choose not to renew by giving written notice 90 days before the expiry date."),
            ("Price review", "Prices are reviewed once a year in line with the United States Consumer Price Index (CPI), capped at 4%."),
            ("Early termination", "The customer may terminate early by paying a penalty of 50% of the remaining fees."),
            ("Contract value", "The estimated annual value of this agreement is USD 34,200."),
            ("Billing and contact", "Payments go to account number 0123 4567 8901 2345. Contact person: Dana Whitfield, dana.whitfield@voxcloud.example, +1 305 555 0147."),
        ]),
        ("CT-NX-04", "NX-S07", "CT-NX-04-espacios-turia.pdf", [
            ("Objeto", "Espacios Turia alquila a Nexova Solutions salas de formación equipadas en Valencia."),
            ("Vigencia", f"Este contrato vence el {_es(end[25])}."),
            ("No renovación", "La parte que no quiera renovar debe avisar por escrito 15 días antes del vencimiento."),
            ("Precio", "El precio es fijo durante toda la vigencia del contrato."),
            ("Rescisión anticipada", "El cliente puede rescindir el contrato en cualquier momento sin penalización."),
            ("Valor del contrato", "El valor anual estimado de este contrato es de 60.480 EUR."),
            billing("ES60 0049 1500 0512 3456 7892", "Teresa Ballester", "teresa.ballester@espaciosturia.example", "+34 600 555 666"),
        ]),
    ]


def price_csv(today: date) -> str:
    lines = [",".join(ingest.PRICE_COLUMNS)]
    first = today.year * 12 + today.month - 1 - 11
    for supplier, (product, unit, currency, base, volume, last) in PRICES.items():
        for i in range(12):
            percent = Decimal(last) if i == 11 else Decimal(_WAVE[i]) if supplier in _DRIFT else Decimal(0)
            price = (Decimal(base) * (1 + percent / 100)).quantize(Decimal("0.01"))
            year, month = divmod(first + i, 12)
            lines.append(f"{supplier},{product},{unit},{currency},{year}-{month + 1:02d},{price},{volume}")
    return "\n".join(lines) + "\n"


def contract_pdf(contract_id: str, clauses: list[tuple[str, str]]) -> bytes:
    pdf = FPDF()
    pdf.set_margins(22, 22, 22)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(0, 9, f"{'Agreement' if clauses[0][0] == 'Scope' else 'Contrato'} {contract_id}", new_x="LMARGIN", new_y="NEXT")
    for number, (title, text) in enumerate(clauses, 1):
        if number == 5:
            pdf.add_page()
        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 6, f"{number}. {title}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def run(folder: Path, today: date | None = None) -> None:
    today = today or date.today()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "proveedores.csv").write_text(SUPPLIERS, encoding="utf-8")
    (folder / "historico-precios.csv").write_text(price_csv(today), encoding="utf-8")
    with Session(database.engine) as session:
        ingest.load_suppliers(session, (folder / "proveedores.csv").read_text(encoding="utf-8"))
        good, doubtful = ingest.load_prices(session, (folder / "historico-precios.csv").read_text(encoding="utf-8"))
        print(f"Histórico: {good} precios, {doubtful} filas dudosas.")
        for contract_id, supplier_id, name, clauses in contracts(today):
            (folder / name).write_bytes(contract_pdf(contract_id, clauses))
            terms = ingest.load_contract(session, contract_id, supplier_id, name, (folder / name).read_bytes())
            print(f"{contract_id}: " + ", ".join(f"{t.kind} {t.status}" for t in terms))
        session.exec(delete(SupplierAlert))
        session.commit()
    service.check_alerts(today)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="modelo simulado (data/eval)")
    args = parser.parse_args()
    from data.eval.offline_backend import offline

    database.create_db_and_tables()
    with offline() if args.offline else nullcontext():
        run(database.DATA_DIR / "contracts")


if __name__ == "__main__":
    main()
