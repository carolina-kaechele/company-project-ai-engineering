"""Agente de incorporaciones: el recorrido real por la API, con el modelo simulado."""
import logging
import re
import sqlite3
import threading
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlmodel import Session, select

from app import database, seed_onboarding
from app.access_catalog import Department, Role
from app.audit_models import AuditEntry
from app.onboarding import graph as graph_module
from app.onboarding import material, questions, service
from app.onboarding.catalog import CONTENT, ORDER, POSITIONS, STAGES, Stage, due_at
from app.onboarding_models import Onboarding, OnboardingNotice
from app.sensitive import find_sensitive
from data.eval.offline_backend import offline
from data.pipelines import rag


@pytest.fixture(autouse=True)
def model(tmp_path, monkeypatch):
    """Checkpoints propios de cada test, y nadie trabajando al acabar."""
    path = tmp_path / "checkpoints.sqlite"

    def fresh():
        return graph_module.build_graph(SqliteSaver(sqlite3.connect(path, check_same_thread=False)))

    built = [fresh()]
    monkeypatch.setattr(service, "_graph", lambda: built[0])
    with offline():
        yield lambda: built.__setitem__(0, fresh())  # reiniciar el servicio
        idle()


def idle():
    barrier = threading.Barrier(4)
    for job in [service._jobs.submit(barrier.wait) for _ in range(4)]:
        job.result(timeout=30)


class Team(dict):
    """Las cuentas se crean al usarlas: cada una cuesta dos hashes de contraseña."""
    _PEOPLE = {
        "patricia": (Role.SUPERVISOR, Department.HUMAN_RESOURCES),
        "tecnica_rrhh": (Role.EMPLOYEE, Department.HUMAN_RESOURCES),
        "javier": (Role.SUPERVISOR, Department.TALENT_SELECTION),
        "otra_jefa": (Role.SUPERVISOR, Department.TALENT_SELECTION),
        "admin": (Role.ADMIN, Department.TECHNOLOGY),
        "lucia": (Role.EMPLOYEE, Department.TALENT_SELECTION),
    }

    def __init__(self, login_as):
        self._login_as = login_as

    def __missing__(self, who):
        role, department = self._PEOPLE[who]
        self[who] = self._login_as(f"{who}@example.com", role=role, department=department)
        return self[who]


@pytest.fixture
def team(login_as):
    return Team(login_as)


class Journey:
    def __init__(self, client, team, **changes):
        self.client, self.team = client, team
        team["lucia"], team["javier"]
        body = {
            "name": "Lucía Ferrer", "email": "lucia@example.com", "manager_name": "Javier Almeida",
            "manager_email": "javier@example.com", "position": "consultor-seleccion", "office": "valencia",
            "start_date": date.today().isoformat(), **changes,
        }
        self.created = client.post("/onboarding", json=body, headers=team["tecnica_rrhh"])
        self.id = self.created.json().get("id")
        self.settle()

    def settle(self):
        for _ in range(400):
            with Session(database.engine) as session:
                if not service.is_running(session, self.id or 0):
                    return self
            time.sleep(0.01)
        raise AssertionError("el agente no termina")

    def me(self):
        return self.client.get("/onboarding/me", headers=self.team["lucia"]).json()

    def post(self, who, path, body=None):
        response = self.client.post(f"/onboarding/{path}", json=body or {}, headers=self.team[who])
        self.settle()
        return response

    def paperwork(self, *stages):
        for stage in stages:
            assert self.post("tecnica_rrhh", f"{self.id}/paperwork", {"stage": stage}).status_code == 202
        return self

    def answer(self, wrong=0):
        me = self.me()
        bank = {q["id"]: q["options"] for doc in material._checks().values() for q in doc}
        answers = {q["id"]: bank[q["id"]][1 if i < wrong else 0] for i, q in enumerate(me["check"])}
        return self.post("lucia", "me/answers", {"stage": me["stage"], "attempt": me["attempt"], "answers": answers})

    def decide(self, who, stage, action="approve", comment=None):
        return self.post(who, f"{self.id}/decision", {"stage": stage, "action": action, "comment": comment})

    def ask(self, question):
        response = self.post("lucia", "me/questions", {"question": question})
        assert response.status_code == 202, response.text
        return self.me()["questions"][-1]

    def until_role(self):
        self.paperwork("welcome", "nda")
        for _ in range(3):
            self.answer()
        return self


@pytest.fixture
def journey(client, team):
    return Journey(client, team)


# --- El recorrido ------------------------------------------------------------------------------


def test_de_la_bienvenida_al_cierre_en_orden(journey):
    seen = [journey.me()["stage"]]
    journey.paperwork("welcome", "nda")
    for _ in range(3):
        seen.append(journey.me()["stage"])
        journey.answer()
    assert journey.me()["waiting_for"] == "manager"
    journey.decide("javier", "role")
    for _ in range(2):
        seen.append(journey.me()["stage"])
        journey.answer()
    closing = journey.me()
    assert (closing["stage"], closing["waiting_for"]) == ("closing", "people_lead")
    assert closing["access_requests"] == ["ATS", "Slack", "Google Workspace"]
    assert journey.decide("patricia", "closing").status_code == 202
    done = journey.me()
    assert (done["stage"], done["stage_name"], done["closed_at"] is not None) == ("done", "Terminada", True)
    assert all(stage["completed_at"] for stage in done["stages"])
    assert seen == ["welcome", "company", "operations", "role", "ways_of_working", "guidelines"]


def test_tras_un_reinicio_sigue_en_la_misma_etapa(journey, model):
    journey.paperwork("welcome", "nda").answer()
    before = journey.me()
    model()  # proceso nuevo: solo queda lo que hay en disco
    assert service._graph().get_state(service._config(journey.id)).next == ("operations_wait",)
    assert {k: v for k, v in journey.me().items()} == before
    journey.answer()
    assert journey.me()["stage"] == "role"


def test_lo_que_llego_antes_de_pararse_se_trata_al_arrancar(journey, model, monkeypatch):
    with monkeypatch.context() as stopped:
        stopped.setattr(service._jobs, "submit", lambda *_: None)
        with pytest.raises(AssertionError):
            journey.paperwork("welcome")
    assert journey.me()["running"] and journey.me()["stage"] == "welcome"
    model()
    service.resume_pending()
    assert journey.settle().me()["stage"] == "nda"


def test_si_se_para_a_mitad_de_un_paso_no_lo_repite_ni_lo_pierde(journey, monkeypatch):
    journey.paperwork("welcome", "nda")
    with monkeypatch.context() as broken:
        broken.setattr(service.AgentTools, "show", lambda *_: 1 / 0)
        with pytest.raises(AssertionError):
            journey.answer()
    service.resume_pending()
    assert journey.settle().me()["stage"] == "operations"


def test_dos_incorporaciones_no_se_mezclan(client, team, login_as, journey):
    team["bruno"] = login_as("bruno@example.com", department=Department.TALENT_SELECTION)
    other = Journey(client, team, email="bruno@example.com", name="Bruno Gil")
    assert other.created.status_code == 201
    journey.paperwork("welcome")
    stages = {o["name"]: o["stage"] for o in client.get("/onboarding", headers=team["patricia"]).json()}
    assert stages == {"Lucía Ferrer": "nda", "Bruno Gil": "welcome"}


# --- Comprobaciones ------------------------------------------------------------------------------


def test_sin_superar_la_comprobacion_no_se_avanza_y_las_preguntas_cambian(journey):
    journey.paperwork("welcome", "nda")
    first = journey.me()
    assert 4 <= len(first["check"]) <= 6
    journey.answer(wrong=2)
    second = journey.me()
    assert (second["stage"], second["attempt"]) == ("company", 1)
    assert second["review"], "tiene que ver lo que ha fallado"
    assert not {q["id"] for q in first["check"]} & {q["id"] for q in second["check"]}
    # Las respuestas de la comprobación anterior ya no valen
    stale = {"stage": "company", "attempt": 0, "answers": {}}
    assert journey.post("lucia", "me/answers", stale).status_code == 409
    assert journey.answer(wrong=1).status_code == 202  # 4 de 5 = 80 %
    assert journey.me()["stage"] == "operations"


def test_los_lineamientos_exigen_el_100(journey):
    journey.until_role().decide("javier", "role")
    journey.answer()
    assert journey.me()["stage"] == "guidelines"
    journey.answer(wrong=1)
    assert journey.me()["stage"] == "guidelines"
    journey.answer()
    assert journey.me()["stage"] == "closing"


def test_a_los_dos_fallos_se_avisa_al_responsable(client, team, journey):
    journey.paperwork("welcome", "nda")
    for expected in (0, 1, 1):
        journey.answer(wrong=3)
        notices = client.get(f"/onboarding/{journey.id}", headers=team["javier"]).json()["notices"]
        warned = [n for n in notices if "no ha superado" in n["message"]]
        assert len(warned) == expected and all(n["recipient"] == "manager" for n in warned)


@pytest.mark.parametrize("position", POSITIONS)
def test_cada_puesto_tiene_material_y_comprobaciones_completas(position):
    for stage in CONTENT:
        titles = {s.title for s in material.content(stage, position)[1]}
        attempts = [material.questions(stage, position, n) for n in (0, 1)]
        assert all(4 <= len(a) <= 6 for a in attempts)
        assert not {q["id"] for q in attempts[0]} & {q["id"] for q in attempts[1]}
        bank = {q["id"]: q for q in material._checks()[material._name(stage, position)]}
        for asked in attempts[0] + attempts[1]:
            assert bank[asked["id"]]["section"] in titles, asked["id"]
            assert len(set(asked["options"])) == 3


def test_el_material_se_adapta_al_puesto():
    ways = {p: str(material.content(Stage.WAYS_OF_WORKING, p)[1]) for p in POSITIONS}
    assert "HubSpot es" not in ways["agente-soporte"] and "Tu herramienta en Soporte" in ways["agente-soporte"]
    assert "Tu herramienta en Ventas" in ways["sdr"]
    assert len({str(material.content(Stage.ROLE, p)) for p in POSITIONS}) == len(POSITIONS)


def test_la_api_no_dice_cual_es_la_correcta(journey):
    journey.paperwork("welcome", "nda")
    check = journey.me()["check"]
    assert set(check[0]) == {"id", "question", "options"}
    bank = {q["id"]: q["options"][0] for q in material._checks()["la-empresa"]}
    assert len({q["options"].index(bank[q["id"]]) for q in check}) > 1  # ni por su posición


# --- Aprobaciones ----------------------------------------------------------------------------------


def test_solo_aprueba_quien_tiene_que_aprobar(journey):
    journey.until_role()
    for who, status in {"otra_jefa": 404, "lucia": 404, "patricia": 403, "admin": 403, "tecnica_rrhh": 403}.items():
        assert journey.decide(who, "role").status_code == status, who
    assert journey.me()["waiting_for"] == "manager"
    journey.decide("javier", "role")
    journey.answer(), journey.answer()
    for who in ("tecnica_rrhh", "javier", "admin"):
        assert journey.decide(who, "closing").status_code == 403, who
    assert journey.me()["stage"] == "closing"


def test_si_el_responsable_cambia_de_departamento_deja_de_poder_aprobar(client, team, journey):
    journey.until_role()
    users = client.get("/users", headers=team["admin"]).json()
    javier = next(u["id"] for u in users if u["email"] == "javier@example.com")
    client.patch(f"/users/{javier}/access", json={"department_id": "dept_marketing"}, headers=team["admin"])
    database.users_table.update({"department_id": "dept_marketing"}, lambda u: u["id"] == javier)
    assert journey.decide("javier", "role").status_code == 404


def test_un_rechazo_vuelve_al_principio_de_la_etapa_con_el_comentario(journey):
    journey.until_role()
    before = journey.me()["attempt"]
    assert journey.decide("javier", "role", "reject").status_code == 422  # sin motivo
    journey.decide("javier", "role", "reject", "Repasa con quién trabajas")
    me = journey.me()
    assert (me["stage"], me["waiting_for"], me["comment"]) == ("role", "hire", "Repasa con quién trabajas")
    assert me["attempt"] == before + 1 and me["content"]
    journey.answer()
    journey.decide("javier", "role")
    assert journey.me()["stage"] == "ways_of_working"


def test_un_cierre_rechazado_sigue_esperando(journey):
    journey.until_role().decide("javier", "role")
    journey.answer(), journey.answer()
    journey.decide("patricia", "closing", "reject", "Falta la reunión de cierre")
    assert (journey.me()["stage"], journey.me()["comment"]) == ("closing", "Falta la reunión de cierre")
    journey.decide("patricia", "closing")
    assert journey.me()["stage"] == "done"


def test_nadie_marca_sus_propios_tramites(client, team, login_as):
    login_as("jefa.rrhh@example.com", role=Role.SUPERVISOR, department=Department.HUMAN_RESOURCES)
    journey = Journey(client, team)
    database.users_table.update({"department_id": "dept_human_resources"}, lambda u: u["email"] == "lucia@example.com")
    assert journey.post("lucia", f"{journey.id}/paperwork", {"stage": "welcome"}).status_code == 403


# --- Accesos -------------------------------------------------------------------------------------


def test_no_hay_accesos_sin_confidencialidad_y_lineamientos(client, team, journey):
    url = f"/onboarding/{journey.id}/access-requests"
    early = client.post(url, headers=team["patricia"])
    assert (early.status_code, early.json()["detail"]) == (
        409, "No se pueden pedir accesos todavía. Falta completar «Acuerdo de confidencialidad» y «Lineamientos»",
    )
    journey.until_role()
    late = client.post(url, headers=team["patricia"]).json()["detail"]
    assert "Lineamientos" in late and "confidencialidad" not in late
    assert journey.me()["access_requests"] == []
    # El agente pasa por la misma puerta
    with pytest.raises(service.AccessDenied):
        service.AgentTools(journey.id).request_access()


# --- Dudas -----------------------------------------------------------------------------------------


def test_una_duda_se_contesta_con_su_fuente_y_no_mueve_la_etapa(journey):
    journey.paperwork("welcome", "nda")
    asked = journey.ask("¿Dónde está la sede?")
    assert asked["status"] == "answered" and "Valencia" in asked["answer"]
    assert asked["source"] == "La empresa · Valencia y Miami"
    assert journey.me()["stage"] == "company"
    journey.answer()
    assert journey.me()["stage"] == "operations"


def test_una_duda_fuera_del_material_se_deriva_y_la_contesta_una_persona(client, team, journey):
    asked = journey.ask("¿Puedo llevar a mi perro a la oficina?")
    assert (asked["status"], asked["answer"]) == ("escalated", None)
    seen = client.get(f"/onboarding/{journey.id}", headers=team["patricia"]).json()
    [notice] = [n for n in seen["notices"] if n["recipient"] == "people_lead"]
    assert "duda" in notice["message"] and "perro" not in notice["message"]
    url = f"{journey.id}/questions/{asked['id']}/reply"
    assert journey.post("patricia", url, {"answer": "Los viernes, sí."}).status_code == 200
    replied = journey.me()["questions"][-1]
    assert (replied["status"], replied["answer"], replied["source"]) == ("replied", "Los viernes, sí.", "Recursos Humanos")


@pytest.mark.parametrize("reply", [
    '{"covered": true, "section": 1, "quote": "Hay perros los viernes en la oficina", "answer": "Sí"}',  # cita inventada
    '{"covered": true, "section": 9, "quote": "La sede está en Valencia", "answer": "Valencia"}',
    '{"covered": true, "section": null, "quote": null, "answer": "Creo que sí"}',
    '{"covered": true, "section": 1, "quote": "La sede está en Valencia (España)", "answer": "Somos 500"}',  # cifra
    "no lo sé",
])
def test_una_respuesta_que_no_se_puede_demostrar_no_sale(monkeypatch, reply):
    monkeypatch.setattr(rag, "_generate", lambda _messages: reply)
    assert questions.answer("¿Dónde está la sede?", "sdr") is None


# --- Plazos --------------------------------------------------------------------------------------------


def test_los_plazos_son_dias_habiles_en_la_hora_de_su_oficina():
    friday = date(2027, 1, 8)
    assert due_at(Stage.WELCOME, friday, "valencia").isoformat() == "2027-01-08T18:00:00+01:00"
    assert due_at(Stage.NDA, friday, "valencia").date() == date(2027, 1, 11)
    assert due_at(Stage.CLOSING, friday, "miami").isoformat() == "2027-01-19T18:00:00-05:00"
    assert [STAGES[s].day for s in ORDER] == [1, 2, 3, 4, 6, 7, 7, 8]


def _notices():
    with Session(database.engine) as session:
        return [(n.recipient, n.key.split(":")[0]) for n in session.exec(select(OnboardingNotice)).all()]


def test_recuerda_un_dia_antes_y_escala_una_sola_vez(journey, monkeypatch):
    sent = []
    monkeypatch.setattr(service.email, "send_notice", lambda to, *_: sent.append(to))
    journey.paperwork("welcome", "nda")
    with Session(database.engine) as session:
        row = session.get_one(Onboarding, journey.id)
        due = due_at(Stage.COMPANY, row.start_date, row.office)
    service.check_deadlines(due - timedelta(hours=25))
    assert _notices() == []
    for _ in range(2):
        service.check_deadlines(due - timedelta(hours=23))
    assert _notices() == [("hire", "reminder")] and sent == ["lucia@example.com"]
    for _ in range(2):
        service.check_deadlines(due + timedelta(minutes=1))
    assert _notices()[1:] == [("manager", "overdue")] and sent[1:] == ["javier@example.com"]


def test_la_confidencialidad_vencida_llega_tambien_a_patricia(journey):
    journey.paperwork("welcome")
    service.check_deadlines(datetime.now(UTC) + timedelta(days=30))
    assert set(_notices()) == {("manager", "overdue"), ("people_lead", "overdue_people")}


# --- Identidad, registro y datos sensibles ---------------------------------------------------------------


def test_el_agente_firma_como_proceso_y_las_personas_como_personas(journey):
    journey.until_role().decide("javier", "role")
    with Session(database.engine) as session:
        entries = session.exec(select(AuditEntry).where(AuditEntry.resource_type == "onboarding")).all()
    by = {(e.action, e.actor_type, e.actor_name) for e in entries}
    assert ("onboarding.stage_completed", "process", "agente-incorporaciones") in by
    assert ("onboarding.paperwork_confirmed", "user", "tecnica_rrhh@example.com") in by
    assert ("onboarding.approve", "user", "javier@example.com") in by


def test_el_agente_no_tiene_mas_herramientas_que_las_del_contrato():
    public = {name for name in vars(service.AgentTools) if not name.startswith("_")}
    assert public == {"show", "complete", "finish", "warn_manager", "request_access", "answer"}


SECRETS = ["Mi DNI es 12345678Z", "Ingresad en ES91 2100 0418 4502 0005 1332", "Mi SSN es 123-45-6789",
           "Cobro 28.000 euros, ¿es normal?", "¿Mi salario de 2100 está bien?", "Pasaporte PAB123456"]


@pytest.mark.parametrize("text", SECRETS)
def test_un_dato_sensible_no_entra_por_ningun_sitio(client, team, journey, caplog, monkeypatch, tmp_path, text):
    prompts = []
    original = rag._generate
    monkeypatch.setattr(rag, "_generate", lambda m: prompts.append(str(m)) or original(m))
    caplog.set_level(logging.DEBUG)
    response = journey.post("lucia", "me/questions", {"question": text})
    assert response.status_code == 422 and "documentos de identidad" in response.json()["detail"]
    secret = re.search(r"\d[\d .-]{2,}\d\w?", text)[0].strip()
    stored = b"".join(p.read_bytes() for p in tmp_path.glob("checkpoints*"))
    with database.engine.connect() as db:
        for table in ("onboarding_question", "onboarding_event", AuditEntry.__tablename__):
            stored += str(db.exec_driver_sql(f"SELECT * FROM {table}").fetchall()).encode()
    for place in (response.text, caplog.text, str(prompts), stored.decode("latin-1"), str(journey.me())):
        assert secret not in place


@pytest.mark.parametrize("text", ["¿Cuándo se cobra la nómina?", "¿En 2011 ya existía Miami?", "¿Son 24 horas?", "Llámame al 6"])
def test_preguntar_por_la_nomina_si_se_puede(text):
    assert find_sensitive(text) is None


def test_los_checkpoints_no_llevan_nombres_ni_correos(journey, tmp_path):
    journey.until_role()
    content = b"".join(p.read_bytes() for p in tmp_path.glob("checkpoints*"))
    assert b"operations" in content
    for personal in (b"Luc\xc3\xada", b"Ferrer", b"example.com", b"Javier"):
        assert personal not in content


# --- Quién ve qué, altas y semilla -------------------------------------------------------------------


def test_cada_uno_ve_lo_suyo(client, team, journey):
    assert [len(client.get("/onboarding", headers=team[w]).json()) for w in ("patricia", "javier", "otra_jefa", "lucia")] == [1, 1, 0, 0]
    assert client.get(f"/onboarding/{journey.id}", headers=team["otra_jefa"]).status_code == 404
    assert client.get("/onboarding/me", headers=team["javier"]).json() is None


@pytest.mark.parametrize(("changes", "status"), [
    ({"position": "astronauta"}, 422), ({"manager_email": "lucia@example.com"}, 422), ({"position": "sdr"}, 422),
    ({"email": "nadie@example.com"}, 422), ({"iban": "ES91"}, 422), ({"name": "Ana 12345678Z"}, 422),
])
def test_un_alta_incoherente_no_se_crea(client, team, changes, status):
    assert Journey(client, team, **changes).created.status_code == status


def test_la_semilla_deja_una_incorporacion_vencida_y_escalada():
    assert seed_onboarding.run("Password123") == 3
    assert seed_onboarding.run("Password123") == 0
    with Session(database.engine) as session:
        rows = {r.hire_name: r for r in session.exec(select(Onboarding)).all()}
        assert {name: row.stage for name, row in rows.items()} == {
            "Lucía Ferrer": "company", "Daniel Ortega": "welcome", "Nora Vidal": "nda",
        }
        nora = rows["Nora Vidal"]
        assert service.summary(session, nora).overdue
        keys = session.exec(select(OnboardingNotice.key).where(OnboardingNotice.onboarding_id == nora.id)).all()
    assert set(keys) == {"overdue:nda", "overdue_people:nda"}
