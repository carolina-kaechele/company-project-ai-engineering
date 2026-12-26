"""Proveedores y contratos: los cuatro escenarios del BRIEFING, con PDF de verdad y el modelo simulado."""
import json
import logging
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlmodel import Session, col, select

from app import database, money, seed_contracts
from app.access_catalog import Department, Role
from app.audit_models import AuditEntry
from app.contract_models import (
    ContractClause,
    ContractTerm,
    DoubtfulRow,
    PriceRecord,
    SupplierAlert,
    SupplierMessage,
    Task,
)
from app.contracts import ingest, scrub, service, supervisor
from app.contracts.catalog import MAX_CONSULTS, Verdict
from app.contracts.legal import ContractTools
from app.contracts.prices import PriceTools
from app.rfp_models import Rfp
from app.services import email
from data.eval.offline_backend import offline
from data.pipelines import rag

SECRETS = ("0418", "0813", "0512", "4567", "Quiroga", "Iriarte", "Whitfield", "Ballester", "@jobreach", "@voxcloud", "555 0147")
TODAY = date.today()


@pytest.fixture(autouse=True)
def model():
    with offline():
        yield


@pytest.fixture
def loaded(tmp_path):
    seed_contracts.run(tmp_path, TODAY)
    return tmp_path


@pytest.fixture
def db(loaded):
    with Session(database.engine) as session:
        yield session


@pytest.fixture
def javier(login_as):
    return login_as("javier.almeida@nexova.example", role=Role.SUPERVISOR, department=Department.TALENT_SELECTION)


@pytest.fixture
def laura(login_as):
    return login_as("laura.mendoza@nexova.example", role=Role.ADMIN)


# --- Ingesta -------------------------------------------------------------------------------------


def test_cada_termino_guarda_su_clausula_su_pagina_y_su_cita(db):
    terms = {(t.contract_id, t.kind): t for t in db.exec(select(ContractTerm)).all()}
    review, leave = terms["CT-NX-01", "price_review"], terms["CT-NX-01", "early_exit"]
    assert (review.status, review.value["review"], review.value["max_percent"], review.clause, review.page) == ("ok", "percent", "3", 4, 1)
    assert "como máximo un 3 %" in review.quote
    assert (leave.value["penalty"], leave.value["amount"], leave.clause, leave.page) == ("months", "3", 5, 2)
    assert terms["CT-NX-01", "notice"].value == {"days": 60, "renews_automatically": True, "renewal_months": 12}
    assert terms["CT-NX-03", "price_review"].value["review"] == "cpi" and "capped at 4%" in terms["CT-NX-03", "price_review"].quote
    assert terms["CT-NX-04", "price_review"].value["review"] == "fixed"
    missing = [key for key, term in terms.items() if term.status != "ok"]
    assert missing == [("CT-NX-02", "early_exit")] and terms[missing[0]].status == "missing"


def test_la_clausula_de_facturacion_no_se_guarda_ni_llega_al_modelo(tmp_path, monkeypatch, caplog):
    prompts, original = [], rag._generate
    monkeypatch.setattr(rag, "_generate", lambda m: prompts.append(json.dumps(m, ensure_ascii=False)) or original(m))
    caplog.set_level(logging.DEBUG)
    seed_contracts.run(tmp_path, TODAY)
    pdf_text = " ".join(
        c.title for c in ingest.read_clauses((tmp_path / "CT-NX-01-jobreach-pro.pdf").read_bytes()) if c.text is None
    )
    assert pdf_text == "Facturación y contacto"  # estaba en el PDF
    with database.engine.connect() as raw:
        stored = "".join(str(raw.exec_driver_sql(f"SELECT * FROM {t}").fetchall()) for t in (
            "contract_clause", "contract_term", "supplier_alert", AuditEntry.__tablename__,
        ))
    assert prompts and "JobReach" in prompts[0]
    for secret in SECRETS:
        for place in (stored, "".join(prompts), caplog.text):
            assert secret not in place, secret


@pytest.mark.parametrize(("change", "reason"), [
    ({"quote": "como máximo un 30 %"}, "la cita no está"),
    ({"max_percent": 30}, "una cifra no está"),
    ({"clause": 2}, "la cita no está"),
    ({"max_percent": None}, "falta la cifra"),
    ({"confident": False}, "ambigua"),
])
def test_una_extraccion_que_no_cuadra_con_el_contrato_queda_como_dudosa(monkeypatch, tmp_path, change, reason):
    original = rag._generate

    def tampered(messages):
        reply = original(messages)
        if "extractor_contratos" not in messages[0]["content"]:
            return reply
        data = json.loads(reply)
        for term in data["terms"]:
            if term["kind"] == "price_review" and term["review"] == "percent":
                term.update(change)
        return json.dumps(data)

    monkeypatch.setattr(rag, "_generate", tampered)
    seed_contracts.run(tmp_path, TODAY)
    with Session(database.engine) as session:
        term = ContractTools(session).terms("CT-NX-01")["price_review"]
        assert term.status == "doubtful" and reason in term.reason
        finding = supervisor.Specialists(session).run(Task(action="contracts.increase", supplier_id="NX-S01"))
    assert finding.verdict is Verdict.UNCLEAR and "dudosa" in finding.text


def test_una_fecha_que_no_es_la_de_la_cita_es_dudosa():
    clause = ingest.Clause(1, "Vigencia", 1, "Este contrato vence el 5 de marzo de 2027.")
    term = ingest._Extracted(kind="expiry", clause=1, quote=clause.text, date="2027-05-03")
    assert "la fecha no es" in ingest._problem(term, {1: clause})
    assert ingest._problem(term.model_copy(update={"date": "2027-03-05"}), {1: clause}) is None


def test_una_fila_dudosa_se_ensena_y_no_entra_en_los_calculos(db):
    header, first, *rest = seed_contracts.price_csv(TODAY).splitlines()
    broken = [
        first.replace(",650.00,", ",,"), "NX-S99,X,u,EUR,2026-01,1,1", rest[0].replace(",EUR,", ",USD,"), rest[1], rest[1],
    ]
    good, doubtful = ingest.load_prices(db, "\n".join([header, *broken]))
    assert (good, doubtful) == (1, 4)
    reasons = {r.source: r.reason for r in db.exec(select(DoubtfulRow)).all()}
    assert "falta" in reasons["historico-precios.csv, fila 2"] and "repetido" in reasons["historico-precios.csv, fila 6"]
    # Con un solo mes no se inventa una variación
    finding = supervisor.Specialists(db).run(Task(action="prices.increase", supplier_id="NX-S01"))
    assert finding.missing == ["precio del mes anterior"] and not finding.figures


def test_un_mes_que_falta_no_se_salta(db):
    row = db.exec(select(PriceRecord).where(PriceRecord.supplier_id == "NX-S01").order_by(col(PriceRecord.month).desc()).offset(1)).first()
    db.delete(row)
    db.commit()
    assert PriceTools(db).change("NX-S01") is None


# --- Escenarios A–D ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("supplier", "percent", "verdict", "limit", "impact", "over"), [
    ("NX-S01", "8.0", Verdict.NOT_ALLOWED, "3", "24960.00", True),
    ("NX-S03", "4.0", Verdict.ALLOWED, "5", "5472.00", True),
    ("NX-S05", "6.0", Verdict.NOT_ALLOWED, "2.9", "2052.00", True),
    ("NX-S07", "2.0", Verdict.NOT_ALLOWED, "0", "1209.60", False),
])
def test_cada_subida_se_cruza_con_su_contrato(db, supplier, percent, verdict, limit, impact, over):
    increase, contract, cost = supervisor.review_increase(db, supplier)
    values = {f.label: f.value for finding in (increase, contract, cost) for f in finding.figures}
    assert values["Variación del último mes"] == Decimal(percent)
    assert contract.verdict is verdict and values["Subida máxima"] == Decimal(limit)
    assert values["Impacto anual"] == Decimal(impact)
    assert ("No supera el umbral" in increase.text) is not over


def test_las_alertas_de_hoy_son_las_que_tocan_y_salen_una_vez(db):
    service.check_alerts(TODAY)
    alerts = {(a.supplier_id, a.kind) for a in db.exec(select(SupplierAlert)).all()}
    assert alerts == {
        ("NX-S01", "increase"), ("NX-S03", "increase"), ("NX-S05", "increase"), ("NX-S07", "increase"),
        ("NX-S01", "expiry"), ("NX-S07", "expiry"), ("NX-S07", "notice"),
    }
    assert len(db.exec(select(SupplierAlert)).all()) == 7


def test_cada_alerta_salta_en_su_dia(db):
    def on(days):
        service.check_alerts(TODAY + timedelta(days=days))
        db.expire_all()
        return {a.key.split(":", 1)[1] for a in db.exec(select(SupplierAlert).where(SupplierAlert.supplier_id == "NX-S01")).all()}

    before = on(4)  # quedan 16 días para la fecha límite, que es hoy + 20
    assert not any(key.startswith("notice") for key in before)
    assert any(key.startswith("notice") for key in on(5))
    assert not any(key.endswith(":30") for key in on(49))
    assert any(key.endswith(":30") for key in on(50))


def test_las_alertas_van_a_javier_y_sin_datos_privados(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(email, "send_notice", lambda to, subject, text: sent.append((to, text)))
    seed_contracts.run(tmp_path, TODAY)
    assert {to for to, _ in sent} == {"javier.almeida@nexova.example"} and len(sent) == 7
    assert not any(secret in text for secret in SECRETS for _, text in sent)


# --- Preguntas del BRIEFING ---------------------------------------------------------------------------


@pytest.mark.parametrize(("question", "expected"), [
    ("¿JobReach Pro puede subirnos un 8%?", ["no permite subir un 8 %", "3 % al año", "cláusula 4, página 1"]),
    ("¿Cuánto nos cuesta al año la subida de VoxCloud?", ["2.052 USD", "1.887,84 EUR"]),
    ("¿Hasta cuándo podemos cancelar JobReach Pro sin quedar atados otro año?",
     [f"{TODAY + timedelta(days=20):%d/%m/%Y}", "se renueva solo por 12 meses", "cláusula 3"]),
    ("¿Qué alternativa tenemos a AssessPro y a qué precio?", ["MindMetrics cotiza 35 EUR"]),
    ("¿Podemos salir antes de tiempo del contrato de AssessPro?", ["no incluye una cláusula de salida anticipada"]),
    ("¿Espacios Turia puede subirnos el precio?", ["no permite subir", "el precio es fijo"]),
    ("¿RingStack puede subirnos el precio?", ["No tenemos contrato con RingStack"]),
])
def test_las_preguntas_del_briefing(db, question, expected):
    answer = supervisor.ask(db, question, TODAY)
    for text in expected:
        assert text in answer.text, answer.text


def test_una_pregunta_que_cruza_los_dos_especialistas(db):
    answer = supervisor.ask(db, "¿Cuánto cuesta la subida de JobReach y el contrato la permite?", TODAY)
    assert {f.agent for f in answer.findings} == {"prices", "contracts"}


def test_lo_que_el_contrato_no_dice_no_se_supone(db):
    answer = supervisor.ask(db, "¿AssessPro nos obliga a contratar un seguro de responsabilidad?", TODAY)
    assert "no dice nada que resuelva eso" in answer.text and answer.findings[0].verdict is Verdict.NO_CLAUSE


def test_una_clausula_inventada_no_sale(db, monkeypatch):
    fake = {"covered": True, "clause": 1, "quote": "AssessPro puede cambiar de tarifa sin avisar", "answer": "Sí, puede."}
    original = rag._generate
    monkeypatch.setattr(rag, "_generate", lambda m: json.dumps(fake) if "especialista_contratos" in m[0]["content"] else original(m))
    finding = supervisor.Specialists(db).run(Task(action="contracts.clause", supplier_id="NX-S03", situation="cambio de tarifa"))
    assert finding.verdict is Verdict.NO_CLAUSE and "Sí, puede" not in finding.text


def test_el_supervisor_no_entra_en_bucle(db, monkeypatch):
    """Un modelo que siempre pide más, y cada vez algo distinto."""
    asked = []
    suppliers = [f"NX-S0{n}" for n in range(1, 9)]

    def insatiable(messages):
        if "Coordinas" not in messages[0]["content"]:
            return '{"conclusion": "Listo"}'
        asked.append(1)
        action = ("prices.history", "prices.increase", "prices.impact", "prices.compare")[len(asked) % 4]
        return json.dumps({"tasks": [{"action": action, "supplier_id": s} for s in suppliers[:4]]})

    monkeypatch.setattr(rag, "_generate", insatiable)
    answer = supervisor.ask(db, "todo", TODAY)
    assert len(answer.findings) == MAX_CONSULTS and len(asked) == 2


def test_un_porcentaje_que_no_esta_en_la_pregunta_no_se_usa():
    raw = {"action": "contracts.increase", "supplier_id": "NX-S01", "percent": 3}
    assert supervisor._valid(raw, "¿Puede subirnos el precio?", {"NX-S01"}).percent is None
    assert supervisor._valid(raw, "¿Puede subirnos un 3%?", {"NX-S01"}).percent == 3
    assert supervisor._valid({**raw, "supplier_id": "NX-S77"}, "3", {"NX-S01"}) is None


# --- Resumen para renegociar y trazabilidad ------------------------------------------------------------


def test_el_resumen_junta_a_los_dos_y_cada_cifra_tiene_origen(client, javier, loaded):
    brief = client.get("/supplier-contracts/NX-S01/brief", headers=javier).json()
    assert {f["agent"] for f in brief["findings"]} == {"prices", "contracts"}
    assert brief["recommendation"].startswith("Reclama la subida: el contrato no la permite. Pide no pasar del 3 %")
    assert "TalentPool Network" in brief["recommendation"] and "44.160 EUR" in brief["recommendation"]
    figures = [f for finding in brief["findings"] for f in finding["figures"]]
    assert figures and all(f["sources"] for f in figures)
    exit_ = next(f for f in brief["findings"] if f["action"] == "contracts.exit")
    assert exit_["figures"][0]["text"] == "78.000 EUR"  # 312.000 / 12 × 3
    assert exit_["figures"][0]["sources"] == ["CT-NX-01, cláusula 5, página 2", "CT-NX-01, cláusula 6, página 2"]


def test_una_cifra_se_rastrea_hasta_su_fila(db, loaded):
    lines = (loaded / "historico-precios.csv").read_text(encoding="utf-8").splitlines()
    current = supervisor.review_increase(db, "NX-S05")[0].figures[1]
    row = int(current.sources[0].rsplit(" ", 1)[1])
    assert lines[row - 1].startswith("NX-S05") and "100.70" in lines[row - 1]


@pytest.mark.parametrize(("before", "after", "expected"), [("650", "702", "8.0"), ("420", "428.40", "2.0"), ("100", "97", "-3.0"), ("0", "5", None)])
def test_variacion(before, after, expected):
    assert money.percent_change(Decimal(before), Decimal(after)) == (expected and Decimal(expected))


def test_cambio_de_moneda_y_formato():
    assert money.to_eur(Decimal(2052), "USD") == Decimal("1887.84")
    with pytest.raises(ValueError):
        money.to_eur(Decimal(1), "GBP")
    assert (money.number(Decimal("1234567.5")), money.number(Decimal("30.0000"))) == ("1.234.567,50", "30")
    assert (money.percent(Decimal("-11.6"), sign=True), money.percent(Decimal("8.0"), sign=True)) == ("−11,6 %", "+8 %")


# --- Mensajes: nada sale sin aprobar ------------------------------------------------------------------------


def draft(client, headers, supplier, extra=None):
    return client.post(f"/supplier-contracts/{supplier}/messages", json={"extra": extra}, headers=headers)


def decide(client, headers, message_id, action="approve", **extra):
    return client.post(f"/supplier-contracts/messages/{message_id}/decision", json={"action": action, **extra}, headers=headers)


def test_un_contrato_grande_lo_firman_javier_y_laura(client, javier, laura, loaded):
    message = draft(client, javier, "NX-S01").json()
    assert message["approvers"] == ["javier.almeida@nexova.example", "laura.mendoza@nexova.example"]
    assert "La cláusula 4 de nuestro contrato CT-NX-01 no lo permite" in message["body"]
    assert decide(client, javier, message["id"]).json()["status"] == "pending"
    assert decide(client, javier, message["id"]).status_code == 409  # no firma dos veces
    assert decide(client, laura, message["id"]).json()["status"] == "approved"


def test_uno_pequeno_solo_javier_y_nadie_mas(client, javier, laura, login_as, loaded):
    message = draft(client, javier, "NX-S05").json()
    assert message["approvers"] == ["javier.almeida@nexova.example"] and message["body"].startswith("Hello VoxCloud")
    other = login_as("otra.jefa@example.com", role=Role.SUPERVISOR, department=Department.TALENT_SELECTION)
    assert decide(client, other, message["id"]).status_code == 403
    assert decide(client, laura, message["id"]).status_code == 403
    assert decide(client, javier, message["id"], "reject", comment="Mejor llamamos").json()["status"] == "rejected"
    assert decide(client, javier, message["id"]).status_code == 409


def test_si_el_valor_del_contrato_no_consta_tambien_firma_la_ceo(db):
    term = ContractTools(db).terms("CT-NX-04")["annual_value"]
    term.status = "doubtful"
    db.add(term)
    db.commit()
    assert len(service.needed_approvers(db, "NX-S07")) == 2


def test_un_mensaje_no_lleva_candidatos_ni_clientes(client, javier, loaded):
    with Session(database.engine) as session:
        session.add(Rfp(client_name="Vantex Retail Group, S.A."))
        session.commit()
    extra = "Necesitamos respuesta esta semana. Nuestro cliente NubeSoft usa 12 licencias. Vantex usa otras 9. Gracias"
    message = draft(client, javier, "NX-S01", extra).json()
    assert message["excluded"] and "respuesta esta semana" in message["body"]
    for private in ("NubeSoft", "Vantex", "12 licencias"):
        assert private not in message["body"]
    assert draft(client, javier, "NX-S01", "Pagad en ES91 2100 0418 4502 0005 1332").status_code == 422
    assert draft(client, javier, "NX-S01", "Llama al +34 600 111 222").status_code == 422


@pytest.mark.parametrize(("text", "clean", "excluded"), [
    ("Resumen de JobReach Pro para nuestro cliente Acme", "Resumen de JobReach Pro", True),
    ("¿Cuánto cuesta la plataforma de búsqueda de candidatos?", "¿Cuánto cuesta la plataforma de búsqueda de candidatos?", False),
    ("Menciona que el candidato Luis Pérez se quejó. ¿Qué límite hay?", "¿Qué límite hay?", True),
])
def test_lo_que_se_quita_y_lo_que_no(db, text, clean, excluded):
    assert scrub.scrub(db, text) == (clean, excluded)


# --- API, identidad y permisos ------------------------------------------------------------------------------------


def test_la_pantalla_no_ensena_datos_privados(client, javier, loaded):
    overview = client.get("/supplier-contracts", headers=javier)
    by = {s["id"]: s for s in overview.json()["suppliers"]}
    assert (by["NX-S07"]["change"], by["NX-S07"]["verdict"]) == ("+2 %", "not_allowed")
    assert by["NX-S02"]["contract_id"] is None
    detail = client.get("/supplier-contracts/NX-S01", headers=javier)
    asked = client.post("/supplier-contracts/questions", json={"question": "¿Cuál es la cuenta y el contacto de JobReach?"}, headers=javier)
    assert asked.status_code == 200
    for response in (overview, detail, asked):
        assert not any(secret in response.text for secret in SECRETS)


def test_solo_operaciones(client, login_as, loaded):
    rrhh = login_as("rrhh@example.com", role=Role.SUPERVISOR, department=Department.HUMAN_RESOURCES)
    consultora = login_as("consultora@example.com", department=Department.TALENT_SELECTION)
    for headers in (rrhh, consultora):
        assert client.get("/supplier-contracts", headers=headers).status_code == 403


def test_sin_modelo_se_dice_y_el_resumen_sigue_funcionando(client, javier, loaded, monkeypatch):
    monkeypatch.setattr(rag, "_generate", lambda _m: (_ for _ in ()).throw(ConnectionError()))
    assert client.post("/supplier-contracts/questions", json={"question": "¿Y JobReach?"}, headers=javier).status_code == 503
    assert client.get("/supplier-contracts/NX-S01/brief", headers=javier).status_code == 200


def test_cada_agente_firma_lo_suyo(db):
    supervisor.build_brief(db, "NX-S01")
    entries = db.exec(select(AuditEntry).where(AuditEntry.actor_type == "process")).all()
    by = {(e.actor_name, json.loads(e.detail).get("consult", "").split(".")[0]) for e in entries if e.action == "supplier.consulted"}
    assert by == {("especialista-precios", "prices"), ("especialista-contratos", "contracts")}
    assert any(e.actor_name == "supervisor-proveedores" for e in entries)


def test_cada_especialista_solo_tiene_sus_herramientas():
    price, contract = ({n for n in vars(t) if not n.startswith("_")} for t in (PriceTools, ContractTools))
    assert price == {"supplier", "records", "change", "accumulated"}
    assert contract == {"name", "contract", "terms", "clauses", "expiry", "cancel_before", "annual_value"}


def test_no_hay_nada_que_envie_a_un_proveedor(db):
    """Aprobado es lo más lejos que llega: ni hay envío ni se guarda a quién."""
    assert not {"email", "to", "recipient"} & set(SupplierMessage.model_fields)
    assert db.exec(select(ContractClause).where(col(ContractClause.text).like("%@%"))).first() is None
