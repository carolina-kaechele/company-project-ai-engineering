"""Cierre mensual: las cifras del BRIEFING, su origen, la revisión y la distribución. Modelo simulado."""
import json
import logging
import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, select

from app import database, money, seed_close
from app.access_catalog import Department, Role
from app.audit_models import AuditEntry
from app.closing import agent, calc, ingest, service
from app.closing.catalog import BY_KEY, INCOME, SPAIN, USA, due_at
from app.closing_models import CloseReport, LedgerEntry, Report
from app.config import settings
from app.services import email
from data.eval.offline_backend import offline
from data.pipelines import rag

MONTH = "2026-11"
CLIENTS = ("Alameda", "NubeSoft", "Litoral", "Mirador", "Brightcart", "Palmetto", "Coralware", "Albufera")
SUPPORT, TRAINING, SELECTION = f"{USA}/soporte/{INCOME}", f"{SPAIN}/formacion/{INCOME}", f"{SPAIN}/seleccion/{INCOME}"
JOBREACH, VOXCLOUD, TRAVEL = f"{SPAIN}/seleccion/plataforma_busqueda", f"{USA}/soporte/telefonia", f"{SPAIN}/general/viajes"


def idle():
    for _ in range(3):  # rechazar encola la versión nueva; aprobar, los envíos
        service._jobs.submit(lambda: None).result(timeout=60)


@pytest.fixture(autouse=True)
def model(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    with offline():
        yield
        idle()


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(email, "send_notice", lambda to, subject, text: sent.append((to, subject, text)))
    return sent


def load(**changes):
    """Los archivos del BRIEFING, con cambios: ledger=función(texto) → texto."""
    files = seed_close.files(MONTH)
    for name, change in changes.items():
        files[f"{name}.csv"] = change(files[f"{name}.csv"])
    with Session(database.engine) as session:
        return ingest.load(session, MONTH, files)


@pytest.fixture
def loaded():
    load()


def report_of(row) -> Report:
    return Report.model_validate(row.content)


@pytest.fixture
def tom(login_as):
    return login_as(settings.CLOSE_REVIEWER_EMAIL, department=Department.SALES)


@pytest.fixture
def laura(login_as):
    return login_as("laura.mendoza@nexova.example", role=Role.ADMIN)


# --- Cifras ---------------------------------------------------------------------------------------


def test_cada_partida_da_la_cifra_del_briefing(loaded):
    with calc.Ledger.open(MONTH) as ledger:
        lines = {line.key: line for line in calc.line_results(ledger)}
    actual = {key: line.actual for key, line in lines.items()}
    assert actual == {
        SELECTION: Decimal(312000), SUPPORT: Decimal(168000), TRAINING: Decimal(96000), JOBREACH: Decimal(28080),
        f"{SPAIN}/seleccion/evaluacion_psicometrica": Decimal(11856), f"{SPAIN}/formacion/salas_formacion": Decimal("5140.80"),
        f"{SPAIN}/general/nomina": Decimal(383000), f"{SPAIN}/general/alquiler": Decimal(18000),
        f"{SPAIN}/general/marketing": Decimal(12400), TRAVEL: None, VOXCLOUD: Decimal(3021),
        f"{USA}/general/nomina": Decimal(94000), f"{USA}/general/alquiler": Decimal(14000),
    }
    percents = [str(line.deviation_percent) for line in lines.values()]
    assert percents == ["4.0", "-11.6", "-20.0", "8.0", "4.0", "2.0", "0.8", "0.0", "3.3", "None", "6.0", "-1.1", "0.0"]
    assert {key for key, line in lines.items() if line.relevant} == {SUPPORT, TRAINING, JOBREACH, VOXCLOUD}
    assert all(len(line.entry_ids) >= 2 for key, line in lines.items() if key != TRAVEL)


def test_el_consolidado_en_euros_cuadra_a_mano(loaded):
    t = report_of(service.generate(MONTH)).totals
    assert t.income_actual == Decimal(312000) + Decimal(168000) * Decimal("0.92") + Decimal(96000) == Decimal(562560)
    assert t.expense_actual == Decimal("458476.80") + Decimal(111021) * Decimal("0.92")
    assert t.result_actual == Decimal("1943.88")
    # Lo que no tiene registros sale de los dos lados
    assert t.excluded == [TRAVEL] and t.expense_budget == Decimal(452440) + Decimal(111850) * Decimal("0.92")


@pytest.mark.parametrize(("budget", "actual", "relevant"), [
    ("100", "105", True), ("100", "95", True), ("100", "104.99", False), ("1000", "1049.6", False), ("0", "50", False),
])
def test_el_umbral_es_igual_o_superior_al_5_y_sin_redondear(budget, actual, relevant):
    assert calc.deviation(Decimal(budget), Decimal(actual))[2] is relevant


def test_dos_cierres_de_los_mismos_datos_dan_las_mismas_cifras(loaded):
    first, second = service.generate(MONTH), service.generate(MONTH)
    assert (first.version, second.version) == (1, 2) and first.figures_hash == second.figures_hash
    assert first.markdown.replace("Versión 1", "Versión 2") == second.markdown
    load(ledger=lambda t: t.replace("96000.00", "96000.01"))
    assert service.generate(MONTH).figures_hash != first.figures_hash


# --- Trazabilidad ------------------------------------------------------------------------------------


def test_cada_cifra_se_reconstruye_desde_sus_registros(loaded):
    report = report_of(service.generate(MONTH))
    csv = {row.split(",")[0]: row.split(",") for row in seed_close.files(MONTH)["ledger.csv"].splitlines()[1:]}
    for line in report.lines:
        if line.actual is not None:
            assert abs(sum(Decimal(csv[i][7]) for i in line.entry_ids)) == line.actual, line.name
        assert line.budget_source.startswith("budget.csv, fila ")
    assert all(e.sources for item in report.explanations for e in item.evidence)


def test_el_anexo_lista_todos_los_registros_del_informe(loaded):
    row = service.generate(MONTH)
    annex = row.markdown.split("## 7. Anexo de trazabilidad")[1]
    for line in report_of(row).lines:
        assert ", ".join(line.entry_ids) in annex
    titles = re.findall(r"^## (\d)\. (.+)$", row.markdown, re.M)
    assert [t for _, t in titles] == [
        "Resumen ejecutivo", "Resultado consolidado en EUR", "Ingresos por línea de negocio", "Gastos por país",
        "Desviaciones relevantes", "Datos faltantes o dudosos", "Anexo de trazabilidad",
    ]
    assert len(report_of(row).summary) <= 5


def test_quien_revisa_ve_los_registros_de_una_cifra(client, tom, laura, loaded):
    row = service.generate(MONTH)
    url = f"/financial-close/{row.id}/records"
    records = client.get(url, params={"line": VOXCLOUD}, headers=tom).json()
    assert [(Decimal(r["amount"]), Decimal(r["quantity"]), r["source"][:10]) for r in records] == [
        (Decimal("-1812.6"), 18, "ledger.csv"), (Decimal("-1208.4"), 12, "ledger.csv"),
    ]
    assert "description" not in records[0]
    income = client.get(url, params={"line": SUPPORT}, headers=tom).text
    assert not any(name in income for name in CLIENTS)
    assert review(client, tom, row.id).status_code == 202
    assert client.get(url, params={"line": VOXCLOUD}, headers=laura).status_code == 403


# --- Datos que faltan o no cuadran ----------------------------------------------------------------------


def test_viajes_sin_registros_se_declara_y_no_es_cero(loaded):
    row = service.generate(MONTH)
    travel = next(line for line in report_of(row).lines if line.key == TRAVEL)
    assert (travel.actual, travel.deviation, travel.deviation_percent, travel.relevant) == (None, None, None, False)
    assert "| Viajes y desplazamientos | 6.000 | Sin registros | — |" in row.markdown
    assert any(m.startswith("Viajes y desplazamientos (España): no hay registros válidos") for m in report_of(row).missing)
    assert "−100 %" not in row.markdown


@pytest.mark.parametrize(("old", "new", "doubt"), [
    ("USD,72000.00", "USD,", "el importe falta"),
    ("USD,72000.00", "USD,-72000.00", "el signo"),
    ("USD,72000.00", "EUR,72000.00", "la moneda"),
    ("2026-11-16", "2026-10-16", "la fecha"),
    ("DOC-0005", "", "documento de origen"),
    ("L-202611-005", "L-202611-004", "repetido"),
    ("soporte,ingresos", "robotica,ingresos", "no está en el plan"),
])
def test_un_registro_dudoso_no_se_suma_y_se_dice(old, new, doubt):
    def change(text):
        lines = text.splitlines()
        assert old in lines[5] and lines[5].startswith("L-202611-005")
        lines[5] = lines[5].replace(old, new, 1)
        return "\n".join(lines)

    assert load(ledger=change) == {"entries": 29, "doubtful": 1}
    report = report_of(service.generate(MONTH))
    support = next(line for line in report.lines if line.key == SUPPORT)
    assert support.actual == Decimal(96000)
    assert any(doubt in m and "No está sumado" in m for m in report.missing)


def test_un_precio_que_no_da_el_importe_es_dudoso():
    assert load(ledger=lambda t: t.replace("precio unitario 702.00 · cantidad 25", "precio unitario 702.00 · cantidad 20"))["doubtful"] == 1


def test_sin_indicadores_no_se_inventa_una_causa():
    load(operations=lambda t: t.splitlines()[0])
    report = report_of(row := service.generate(MONTH))
    support = next(e for e in report.explanations if e.key == SUPPORT)
    assert support.hypothesis is None and "**Sin explicación.**" in row.markdown
    assert any("Soporte externalizado: faltan indicadores" in m for m in report.missing)


@pytest.mark.parametrize("change", [lambda t: "\n".join(t.splitlines()[:-1]), lambda t: t.replace("190000.00", "mucho"), lambda t: "a,b\n1,2"])
def test_sin_un_presupuesto_fiable_no_se_carga_nada(loaded, change):
    with pytest.raises(ingest.IngestError):
        load(budget=change)
    with calc.Ledger.open(MONTH) as ledger:
        assert len(ledger.budget()) == 13  # lo de antes sigue ahí


# --- Hipótesis ----------------------------------------------------------------------------------------------


def test_cada_desviacion_lleva_su_hipotesis_y_sus_cifras(loaded):
    found = {e.key: e for e in report_of(service.generate(MONTH)).explanations}
    assert list(found) == [SUPPORT, TRAINING, JOBREACH, VOXCLOUD]
    assert "4.200 frente a 4.750" in found[SUPPORT].hypothesis and "tarifa por hora estable" in found[SUPPORT].hypothesis
    assert "12 frente a 15" in found[TRAINING].hypothesis
    assert "40 a 702 EUR" in found[JOBREACH].hypothesis and "650 EUR" in found[JOBREACH].hypothesis
    assert "30 a 100,70 USD" in found[VOXCLOUD].hypothesis and "95 USD" in found[VOXCLOUD].hypothesis
    assert all(re.match("Probablemente|Los datos apuntan", e.hypothesis) for e in found.values())


@pytest.mark.parametrize("text", ["Probablemente se perdieron 999 horas.", "Probablemente NubeSoft redujo su pedido.", "Fue la inflación del 7,3 %"])
def test_una_hipotesis_con_una_cifra_o_un_cliente_que_no_toca_no_sale(loaded, monkeypatch, text):
    steps = iter([])

    def liar(_messages):
        nonlocal steps
        step = next(steps, None)
        if step is None:
            steps = iter([{"hypothesis": text}])
            step = {"tool": "entries_by_size"}
        return json.dumps(step)

    monkeypatch.setattr(rag, "_generate", liar)
    row = service.generate(MONTH)
    assert text not in row.markdown and "NubeSoft" not in row.markdown
    assert all(e.hypothesis is None for e in report_of(row).explanations)
    assert ("Hay un cliente relevante" in row.markdown) is ("NubeSoft" in text)


def test_sin_modelo_el_informe_sale_con_sus_cifras(loaded, monkeypatch):
    good = service.generate(MONTH)
    monkeypatch.setattr(rag, "_generate", lambda _m: (_ for _ in ()).throw(ConnectionError()))
    row = service.generate(MONTH)
    assert row.figures_hash == good.figures_hash and row.markdown.count("**Sin explicación.**") == 4


def test_un_modelo_que_no_acaba_nunca_se_corta(loaded, monkeypatch):
    calls = []
    monkeypatch.setattr(rag, "_generate", lambda _m: calls.append(1) or '{"tool": "operations"}')
    service.generate(MONTH)
    assert len(calls) <= 4 * agent.MAX_STEPS


# --- Revisión y distribución ------------------------------------------------------------------------------------


def review(client, headers, report_id, action="approve", comment=None):
    response = client.post(f"/financial-close/{report_id}/review", json={"action": action, "comment": comment}, headers=headers)
    idle()
    return response


def test_nada_se_distribuye_hasta_que_lo_aprueba_tom(client, tom, laura, loaded, outbox):
    row = service.generate(MONTH)
    assert [to for to, *_ in outbox] == [settings.CLOSE_REVIEWER_EMAIL]
    assert client.get(f"/financial-close/{row.id}", headers=laura).status_code == 404
    assert client.get("/financial-close", headers=laura).json()["reports"] == []
    assert review(client, laura, row.id).status_code == 403  # ni la CEO, aunque sea admin
    with pytest.raises(PermissionError):
        service.distribute(row.id)
    assert len(outbox) == 1

    assert review(client, tom, row.id).status_code == 202
    assert sorted(to for to, *_ in outbox[1:]) == sorted(settings.CLOSE_RECIPIENTS)
    assert outbox[1][2] == row.markdown
    received = client.get(f"/financial-close/{row.id}", headers=laura).json()
    assert (received["status"], received["can_review"], received["recipients"]) == ("approved", False, [])
    assert review(client, tom, row.id, "reject", "Tarde").status_code == 409


def test_un_rechazo_hace_otra_version_con_los_comentarios_y_las_mismas_cifras(client, tom, loaded, outbox):
    row = service.generate(MONTH)
    assert review(client, tom, row.id, "reject").status_code == 422  # sin decir por qué
    assert review(client, tom, row.id, "reject", "Explica mejor las horas de soporte").status_code == 202
    latest, first = client.get("/financial-close", headers=tom).json()["reports"]
    assert (latest["version"], latest["status"], first["status"]) == (2, "in_review", "rejected")
    new = client.get(f"/financial-close/{latest['id']}", headers=tom).json()
    assert "Revisado con los comentarios recibidos" in new["markdown"]
    with Session(database.engine) as session:
        assert len({r.figures_hash for r in session.exec(select(CloseReport)).all()}) == 1
    assert not set(settings.CLOSE_RECIPIENTS) & {to for to, *_ in outbox}


def test_un_comentario_que_nombra_a_un_cliente_no_llega_al_modelo_ni_al_informe(client, tom, loaded, monkeypatch, outbox):
    prompts, original = [], rag._generate
    monkeypatch.setattr(rag, "_generate", lambda m: prompts.append(str(m)) or original(m))
    row = service.generate(MONTH)
    review(client, tom, row.id, "reject", "La caída es de Brightcart. Explica mejor la tarifa")
    latest = client.get("/financial-close", headers=tom).json()["reports"][0]
    markdown = client.get(f"/financial-close/{latest['id']}", headers=tom).json()["markdown"]
    assert "Hay un cliente relevante en esta desviación" in markdown
    assert "Explica mejor la tarifa" in prompts[-1]
    for place in (markdown, "".join(prompts), "".join(text for *_, text in outbox)):
        assert "Brightcart" not in place


def test_un_envio_que_falla_se_repite_solo_para_quien_falta(client, tom, loaded, monkeypatch):
    sent, broken = [], {"elena.vargas@nexova.example"}

    def flaky(to, *_):
        if to in broken:
            raise ConnectionError
        sent.append(to)

    monkeypatch.setattr(email, "send_notice", flaky)
    row = service.generate(MONTH)
    review(client, tom, row.id)
    assert "elena.vargas@nexova.example" not in sent
    broken.clear()
    service.resume_distribution()
    idle()
    assert sorted(sent[1:]) == sorted(settings.CLOSE_RECIPIENTS)


# --- Calendario ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("month", "expected"), [
    ("2026-11", "2026-12-03T06:00:00+01:00"), ("2026-12", "2027-01-05T06:00:00+01:00"), ("2027-04", "2027-05-05T06:00:00+02:00"),
])
def test_el_tercer_dia_habil_a_las_seis_de_valencia(month, expected):
    assert due_at(month).isoformat() == expected


def test_se_hace_solo_cuando_toca_y_una_vez(loaded, outbox):
    madrid = ZoneInfo("Europe/Madrid")
    for now in (datetime(2026, 12, 3, 5, 59, tzinfo=madrid), datetime(2026, 12, 3, 6, 0, tzinfo=madrid), datetime(2026, 12, 3, 6, 10, tzinfo=madrid)):
        service.run_due(now)
        idle()
    with Session(database.engine) as session:
        assert [(r.month, r.version) for r in session.exec(select(CloseReport)).all()] == [(MONTH, 1)]
    assert service.next_run(datetime(2026, 12, 3, 7, tzinfo=madrid)).isoformat() == "2027-01-05T06:00:00+01:00"


def test_si_ese_dia_no_hay_datos_avisa_una_vez_y_lo_hace_al_llegar(outbox):
    now = datetime(2026, 12, 4, 9, tzinfo=ZoneInfo("Europe/Madrid"))
    service.run_due(now), service.run_due(now)
    assert len(outbox) == 1 and "todavía no hay datos" in outbox[0][2]
    load()
    service.run_due(now)
    idle()
    assert "está listo" in outbox[1][2]


# --- Seguridad ---------------------------------------------------------------------------------------------------------


def test_el_agente_solo_puede_leer(loaded):
    with calc.Ledger.open(MONTH) as ledger:
        entry = ledger.entries()[0]
        entry.amount = Decimal(1)
        ledger._session.add(entry)
        with pytest.raises(DBAPIError):
            ledger._session.flush()
    with Session(database.engine) as session:  # y fuera se puede volver a escribir
        assert session.exec(select(LedgerEntry)).first().amount == Decimal(96000)
        session.add(LedgerEntry(month="2020-01", entry_id="x", currency="EUR", source_ref="x", source="x"))
        session.commit()


def test_ni_clientes_ni_cuentas_en_ningun_sitio(monkeypatch, caplog, outbox, client, tom):
    prompts, original = [], rag._generate
    monkeypatch.setattr(rag, "_generate", lambda m: prompts.append(str(m)) or original(m))
    caplog.set_level(logging.DEBUG)
    iban = "ES91 2100 0418 4502 0005 1332"
    load(ledger=lambda t: t.replace("Campañas · lote 1", f"Campañas · pago a {iban}").replace("Nómina agregada · lote 1", "Nómina de Ana Ruiz"))
    row = service.generate(MONTH)
    api = client.get(f"/financial-close/{row.id}", headers=tom).text
    with database.engine.connect() as raw:
        stored = "".join(str(raw.exec_driver_sql(f"SELECT * FROM {t}").fetchall()) for t in ("ledger_entry", "close_report", AuditEntry.__tablename__))
    for private in (*CLIENTS, "0418", "Ana Ruiz"):
        for place in (row.markdown, api, "".join(prompts), caplog.text, stored, str(outbox)):
            assert private not in place, private


def test_el_agente_firma_como_proceso(client, tom, loaded, outbox):
    row = service.generate(MONTH)
    review(client, tom, row.id)
    with Session(database.engine) as session:
        entries = session.exec(select(AuditEntry).where(AuditEntry.resource_type == "close_report")).all()
    by = {(e.action, e.actor_type, e.actor_name) for e in entries}
    assert {("close.generated", "process", "agente-cierre"), ("close.distributed", "process", "agente-cierre"),
            ("close.approve", "user", settings.CLOSE_REVIEWER_EMAIL)} == by


def test_nadie_mas_entra(client, login_as, loaded):
    admin = login_as("otro.admin@example.com", role=Role.ADMIN)
    assert client.get("/financial-close", headers=admin).status_code == 403


def test_las_cuentas_en_euros_no_pierden_centimos():
    assert money.cents(money.to_eur(Decimal("0.01"), "USD")) == Decimal("0.01")
    assert (money.number(Decimal(-32240)), money.percent(Decimal(0), sign=True)) == ("−32.240", "0 %")
    assert len(BY_KEY) == 13
