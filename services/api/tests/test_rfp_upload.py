"""POST /rfp/uploads: del PDF al análisis y al borrador, con el flujo real y la BD. El modelo, simulado."""
import json
import threading
import time

import pytest
from local_mcp import ROOT

from app.access_catalog import Department
from app.services import rfp as service
from app.services.pubsub import pubsub
from data.eval.offline_backend import offline
from data.pipelines.rfp_intake import intake
from data.pipelines.rfp_intake.llm import AgentError

PDFS = ROOT / "tests" / "fixtures" / "rfp"


@pytest.fixture(autouse=True)
def model():
    with offline():
        yield
        # Un análisis de otro test no puede seguir escribiendo en la BD del siguiente
        for _ in range(2):  # el análisis encola la redacción
            barrier = threading.Barrier(4)
            for job in [service._jobs.submit(barrier.wait) for _ in range(4)]:
                job.result(timeout=30)


@pytest.fixture
def only_intake(monkeypatch):
    """Para los tests de la Parte 1: no se empieza a redactar."""
    monkeypatch.setattr(service, "start_drafting", lambda _ticket_id: None)


def upload(client, headers, number=1, **extra):
    content = extra.get("content", (PDFS / f"nexova-request-{number}.pdf").read_bytes())
    return client.post(
        "/rfp/uploads", files={"file": (extra.get("name", "vantex.pdf"), content, "application/pdf")}, headers=headers
    )


def wait(client, headers, ticket_id, done=lambda t: t["status"] != "analizando" or t["failed"]):
    for _ in range(200):
        ticket = client.get(f"/rfp/tickets/{ticket_id}", headers=headers).json()
        if done(ticket):
            return ticket
        time.sleep(0.05)
    raise AssertionError(f"sigue en {ticket['status']}")


def test_ventas_ve_que_pedir_a_quien_sin_abrir_el_pdf(client, auth_headers, only_intake):
    response = upload(client, auth_headers)
    assert (response.status_code, response.json()["status"]) == (202, "analizando")
    ticket = wait(client, auth_headers, response.json()["ticket_id"])
    assert (ticket["status"], ticket["client_name"], ticket["client_hq"]) == (
        "analisis_completo", "Vantex Retail Group, S.A.", "Spain",
    )
    assert [(s["department_id"], s["contact"]) for s in ticket["sections"]] == [
        ("seleccion", "Javier Almeida"), ("capacitacion", "Elena Vargas"),
    ]
    assert all(s["key_aspects"] and s["requests"] and s["open_questions"] for s in ticket["sections"])
    assert "Javier Almeida" in ticket["summary"]
    assert ticket["readability"]["estimated_tokens"] > 200
    # El PDF está en data/raw/, con el nombre del ticket
    assert (service.RAW_DIR / "rfp" / f"{ticket['ticket_id']}.pdf").read_bytes().startswith(b"%PDF")


def test_responde_antes_de_que_acabe_el_analisis(client, auth_headers, only_intake, monkeypatch):
    gate = threading.Event()
    original = intake.ask_json
    monkeypatch.setattr(intake, "ask_json", lambda *a: gate.wait(10) and original(*a))
    ticket_id = upload(client, auth_headers).json()["ticket_id"]
    assert client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers).json()["status"] == "analizando"
    gate.set()
    assert wait(client, auth_headers, ticket_id)["status"] == "analisis_completo"


def test_un_descarte_no_para_a_los_demas_ni_avisa(client, auth_headers, only_intake, monkeypatch):
    announced = []
    monkeypatch.setattr(pubsub, "publish", lambda channel, message: announced.append(message[1].client_name))
    vendor, real = (upload(client, auth_headers, n).json()["ticket_id"] for n in (3, 2))
    assert wait(client, auth_headers, vendor)["status"] == "descartado"
    assert wait(client, auth_headers, real)["status"] == "analisis_completo"
    assert wait(client, auth_headers, vendor)["status_reason"]
    assert announced == ["NubeSoft"]  # Ventas solo recibe avisos de RFP de verdad


def test_si_falla_el_modelo_el_ticket_se_queda_y_se_reintenta(client, auth_headers, only_intake, monkeypatch):
    original = intake.ask_json

    def down(*_):
        raise AgentError("el modelo no responde")

    monkeypatch.setattr(intake, "ask_json", down)
    ticket_id = upload(client, auth_headers).json()["ticket_id"]
    failed = wait(client, auth_headers, ticket_id)
    assert (failed["status"], failed["failed"]) == ("analizando", True)
    assert "Vuelve a intentarlo" in failed["status_reason"]

    monkeypatch.setattr(intake, "ask_json", original)
    assert client.post(f"/rfp/tickets/{ticket_id}/retry", headers=auth_headers).status_code == 202
    assert wait(client, auth_headers, ticket_id)["status"] == "analisis_completo"
    assert client.post(f"/rfp/tickets/{ticket_id}/retry", headers=auth_headers).status_code == 409


def test_lo_interrumpido_al_parar_la_api_se_puede_reintentar(client, auth_headers, monkeypatch):
    monkeypatch.setattr(service._jobs, "submit", lambda *a: None)
    ticket_id = upload(client, auth_headers).json()["ticket_id"]
    service.fail_interrupted()
    ticket = client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers).json()
    assert (ticket["failed"], ticket["status_reason"]) == (True, "El trabajo se interrumpió")


@pytest.mark.parametrize(("content", "status"), [(b"MZ\x90 no es un pdf", 415), (b"%PDF-" + b"0" * 11_000_000, 413)])
def test_solo_pdf_y_con_limite(client, auth_headers, content, status):
    assert upload(client, auth_headers, content=content).status_code == status


def test_el_nombre_del_archivo_no_elige_la_ruta(client, auth_headers):
    ticket_id = upload(client, auth_headers, name="../../../etc/passwd.pdf").json()["ticket_id"]
    wait(client, auth_headers, ticket_id)
    assert (service.RAW_DIR / "rfp" / f"{ticket_id}.pdf").exists()


def test_trazas_en_orden(client, auth_headers, only_intake):
    ticket_id = upload(client, auth_headers, 2).json()["ticket_id"]
    wait(client, auth_headers, ticket_id)
    runs = client.get(f"/rfp/tickets/{ticket_id}/runs", headers=auth_headers).json()
    assert [r["agent"] for r in runs] == [
        "converter", "classifier", "metadata_extractor", "orchestrator", "department_worker", "synthesizer",
    ]
    assert all(r["output"] is not None and r["started_at"] for r in runs)


def test_solo_ventas(client, login_as):
    outsider = login_as("hr@example.com", department=Department.HUMAN_RESOURCES)
    assert upload(client, outsider).status_code == 403
    assert client.get("/rfp/tickets/tkt_0001", headers=outsider).status_code == 403


def test_un_ticket_que_no_existe(client, auth_headers):
    for ticket_id in ("tkt_9999", "tkt_x", "1", "tkt_²"):
        assert client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers).status_code == 404
        assert json.dumps(client.get(f"/rfp/tickets/{ticket_id}/runs", headers=auth_headers).json()) == "[]"


# --- Parte 2 -------------------------------------------------------------------------------


def drafted(ticket):
    return bool(ticket["sections"]) and all(s["section_status"] in ("passed", "needs_human_review") for s in ticket["sections"])


def test_el_analisis_sigue_solo_hasta_el_borrador_evaluado(client, auth_headers):
    ticket_id = upload(client, auth_headers, 2).json()["ticket_id"]
    ticket = wait(client, auth_headers, ticket_id, drafted)
    [section] = ticket["sections"]
    assert (ticket["status"], section["section_status"], section["iterations"]) == ("en_evaluación", "passed", 2)
    assert "SLA de respuesta de 24 horas" in section["draft_content"]["content"]
    assert section["evaluation_results"]["overall_pass"] is True
    assert "support-sla-24h" in section["evaluation_results"]["compliance"]["rule_ids"]

    agents = [r["agent"] for r in client.get(f"/rfp/tickets/{ticket_id}/runs", headers=auth_headers).json()]
    assert agents.count("generator_soporte") == 2 and agents.count("compliance_evaluator") == 2


def test_lo_que_no_pasa_llega_a_una_persona_con_su_borrador(client, auth_headers, monkeypatch):
    from data.eval import offline_rfp

    original = offline_rfp._draft
    monkeypatch.setattr(offline_rfp, "_draft", lambda d, text: {**original(d, text), **({"currency": "USD"} if d == "seleccion" else {})})
    ticket_id = upload(client, auth_headers, 1).json()["ticket_id"]
    ticket = wait(client, auth_headers, ticket_id, lambda t: t["status"] == "needs_human_review")
    selection, training = ticket["sections"]
    assert (selection["section_status"], selection["iterations"]) == ("needs_human_review", 3)
    assert selection["draft_content"]["content"]
    assert selection["evaluation_results"]["compliance"]["violations"][0]["rule_id"] == "currency-by-hq"
    assert training["section_status"] == "passed"


def test_reintentar_la_redaccion_no_repite_lo_que_ya_estaba(client, auth_headers, monkeypatch):
    from data.pipelines.rfp_intake import drafting

    original = drafting.ask_json

    def broken(role, *args):
        if role == "redactor de capacitacion":
            time.sleep(0.3)  # que a selección le dé tiempo a acabar
            raise AgentError("caído")
        return original(role, *args)

    monkeypatch.setattr(drafting, "ask_json", broken)
    ticket_id = upload(client, auth_headers, 1).json()["ticket_id"]
    failed = wait(client, auth_headers, ticket_id, lambda t: t["failed"])
    assert [s["section_status"] for s in failed["sections"]] == ["passed", None]

    monkeypatch.setattr(drafting, "ask_json", original)
    client.post(f"/rfp/tickets/{ticket_id}/retry", headers=auth_headers)
    wait(client, auth_headers, ticket_id, drafted)
    agents = [r["agent"] for r in client.get(f"/rfp/tickets/{ticket_id}/runs", headers=auth_headers).json()]
    assert agents.count("generator_seleccion") == 1 and agents.count("converter") == 1


def test_el_nombre_de_otro_cliente_no_puede_salir(client, auth_headers, only_intake):
    first = upload(client, auth_headers, 1).json()["ticket_id"]
    wait(client, auth_headers, first)
    second = upload(client, auth_headers, 2).json()["ticket_id"]
    wait(client, auth_headers, second)
    assert service.SqlStore().other_clients(second) == ["Vantex Retail Group, S.A."]
