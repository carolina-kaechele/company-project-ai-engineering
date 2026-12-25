"""Registro de auditoría: inmutable, completo, con actor claro y con alcance por departamento."""
import inspect
import json

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

from app import database, seed_access, seed_audit
from app.access_catalog import Department, Role
from app.agent import nodes, planner
from app.services import audit

INCIDENT = {
    "title": "VPN", "description": "texto privado del cliente", "category": "technical_failure",
    "origin": "internal", "branch": "central",
}


@pytest.fixture
def team(client):
    seed_access.run("Password123")

    def headers(email):
        res = client.post("/auth/login", data={"username": email, "password": "Password123"})
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return {row["email"].split(".")[0]: headers(row["email"]) for row in seed_access.USERS_SEED}


def entries(client, headers, **params) -> list[dict]:
    response = client.get("/audit", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def tamper(sql: str) -> None:
    """Lo que haría alguien con acceso a la base de datos: quitar los triggers y tocar una fila."""
    with Session(database.engine) as session:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER ALL"))
        else:
            session.execute(text("DROP TRIGGER audit_log_no_update"))
            session.execute(text("DROP TRIGGER audit_log_no_delete"))
        session.execute(text(sql))
        session.commit()


# --- Inmutable ----------------------------------------------------------------------------------


@pytest.mark.parametrize("sql", [
    "UPDATE audit_log SET actor_name = 'otra persona'", "DELETE FROM audit_log",
])
def test_la_base_de_datos_rechaza_cambiar_o_borrar(client, team, sql):
    with Session(database.engine) as session:
        with pytest.raises(DBAPIError, match="solo escritura"):
            session.execute(text(sql))
        session.rollback()
    assert client.get("/audit/verify", headers=team["sergio"]).json()["valid"] is True


def test_la_aplicacion_no_tiene_ninguna_via_para_modificarlo(client):
    methods = {
        method for path, item in client.get("/openapi.json").json()["paths"].items()
        if path.startswith("/audit") for method in item
    }
    assert methods == {"get", "post"}
    source = inspect.getsource(audit)
    assert not any(call in source for call in ("session.delete", "delete(", "update(", ".merge("))


@pytest.mark.parametrize("sql", [
    "UPDATE audit_log SET detail = '[]' WHERE id = 3",
    "UPDATE audit_log SET actor_name = 'otra persona' WHERE id = 3",
    "DELETE FROM audit_log WHERE id = 3",
])
def test_alterar_una_entrada_rompe_la_cadena(client, team, sql):
    seed_audit.run()
    before = client.get("/audit/verify", headers=team["sergio"]).json()
    assert before["valid"] and before["checked"] >= 18
    tamper(sql)
    after = client.get("/audit/verify", headers=team["sergio"]).json()
    assert after["valid"] is False
    assert after["broken_at"] == (4 if sql.startswith("DELETE") else 3)


# --- Completo ---------------------------------------------------------------------------------------


def test_quien_que_cuando_y_desde_donde(client, team, login_as):
    boss = login_as("jefa@example.com", role=Role.SUPERVISOR, department=Department.CUSTOMER_SUPPORT)
    incident = client.post("/api/incidents", json=INCIDENT, headers=boss).json()
    client.patch(f"/api/incidents/{incident['id']}/status", json={"status": "in_progress"}, headers=boss)

    changed, created = entries(client, team["sergio"], resource_id=incident["id"])
    assert (created["action"], changed["action"]) == ("incident.created", "incident.status_changed")
    assert changed["detail"] == {"before": "open", "after": "in_progress"}
    assert (changed["actor_type"], changed["actor_name"]) == ("user", "jefa@example.com")
    assert changed["origin"] == "testclient" and changed["created_at"]
    assert "texto privado" not in json.dumps([created, changed])


def test_usuarios_roles_y_sesiones(client, team):
    new = client.post("/users", json={"email": "n@example.com", "password": "Password123"}, headers=team["sergio"]).json()
    url = f"/users/{new['id']}"
    client.patch(f"{url}/assignment", json={"role_id": "role_supervisor"}, headers=team["sergio"])
    client.put(url, json={"password": "OtraClave456", "is_active": False}, headers=team["sergio"])
    client.post("/auth/login", data={"username": "n@example.com", "password": "mal"})
    client.post("/auth/login", data={"username": "no-existe@example.com", "password": "Password123"})
    client.delete(f"{url}?confirm=true", headers=team["sergio"])

    log = entries(client, team["sergio"], limit=100)
    actions = [e["action"] for e in log]
    for expected in ("user.created", "user.assignment_changed", "user.deactivated", "user.deleted", "auth.login_succeeded"):
        assert expected in actions
    assert actions.count("auth.login_failed") == 2
    [assigned] = [e for e in log if e["action"] == "user.assignment_changed"]
    assert assigned["detail"] == {"before": {"role_id": "role_employee"}, "after": {"role_id": "role_supervisor"}}
    # Ni contraseñas ni el email de un login que no existe
    assert not any(secret in json.dumps(log) for secret in ("OtraClave456", "Password123", "no-existe@"))


def test_ver_el_perfil_de_un_candidato_queda_registrado(client, team):
    event = {"action": "candidate.profile_viewed", "resource_id": "CAND-7"}
    assert client.post("/audit/candidate-events", json=event, headers=team["javier"]).status_code == 204
    [entry] = entries(client, team["javier"], resource_id="CAND-7")
    assert (entry["actor_name"], entry["action"]) == ("javier.talent@nexova.example", "candidate.profile_viewed")
    # El actor no se puede elegir, ni usar esta vía para inventar otras acciones
    for bad in ({**event, "actor_id": "x"}, {**event, "action": "user.deleted"}):
        assert client.post("/audit/candidate-events", json=bad, headers=team["javier"]).status_code == 422
    assert client.post("/audit/candidate-events", json=event, headers=team["megan"]).status_code == 403


def test_un_agente_se_distingue_de_una_persona(client, team, monkeypatch):
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["incidents"]}')
    monkeypatch.setattr(nodes.rag, "retrieve", lambda q: [])
    client.post("/agent/query", json={"question": "¿Qué avisos hay?"}, headers=team["megan"])
    [entry] = entries(client, team["sergio"], actor_type="process")
    assert (entry["actor_id"], entry["action"]) == ("first_line_support", "agent.called_incidents")
    assert entry["origin"].startswith("run:")
    me = client.get("/users", headers=team["sergio"]).json()
    assert entry["detail"]["on_behalf_of"] == next(u["id"] for u in me if u["email"].startswith("megan"))


# --- Quién lo ve ---------------------------------------------------------------------------------------


def test_cada_rol_ve_lo_que_dice_el_briefing(client, team):
    assert seed_audit.run() == 18
    assert seed_audit.run() == 0  # no se duplica
    assert client.get("/audit", headers=team["elena"]).status_code == 403
    assert client.get("/audit/verify", headers=team["javier"]).status_code == 403

    departments = {e["department_id"] for e in entries(client, team["javier"], limit=100)}
    assert departments == {"dept_talent_selection"}
    assert {e["department_id"] for e in entries(client, team["megan"], limit=100)} == {"dept_sales"}
    everything = {e["department_id"] for e in entries(client, team["sergio"], limit=100)}
    assert {"dept_talent_selection", "dept_sales", "dept_technology"} <= everything
    # Un filtro no amplía el alcance
    assert entries(client, team["javier"], actor="megan") == []


def test_filtros_y_paginacion(client, team):
    seed_audit.run()
    admin = team["sergio"]
    assert {e["action"] for e in entries(client, admin, action="deal.status_updated")} == {"deal.status_updated"}
    assert len(entries(client, admin, resource_type="candidate", resource_id="CAND-1001")) == 4
    assert {e["actor_name"] for e in entries(client, admin, actor="MEGAN")} == {"megan.sales@nexova.example"}
    assert entries(client, admin, actor="%") == []  # no es un comodín
    old = entries(client, admin, action="vacancy.created")[0]["created_at"]
    assert entries(client, admin, action="vacancy.created", since=old) != []
    assert entries(client, admin, action="vacancy.created", until=old) == []

    seen, before = [], None
    while True:
        page = client.get("/audit", params={"limit": 7, **({"before_id": before} if before else {})}, headers=admin).json()
        seen += [e["id"] for e in page["items"]]
        before = page["next_before_id"]
        if before is None:
            break
    assert seen == sorted(set(seen), reverse=True) and len(seen) >= 18
    assert client.get("/audit?limit=101", headers=admin).status_code == 422


def test_si_no_se_puede_registrar_la_accion_da_error(client, team, monkeypatch):
    def broken(*_args, **_kwargs):
        raise ConnectionError("sin base de datos")

    monkeypatch.setattr(audit, "record", broken)
    body = {"title": "x", "body": "x"}
    assert client.post("/internal-reports", json=body, headers=team["javier"]).status_code == 500
