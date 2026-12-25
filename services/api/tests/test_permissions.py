"""Roles y departamentos: las pruebas que pide Legal en el BRIEFING, llamando a la API.

Javier y Megan tienen el mismo rol (supervisor) y distinto departamento.
"""
import ast
from pathlib import Path

import pytest

from app import seed_access
from app.access_catalog import Department, Role
from app.agent import planner
from app.database import users_table
from app.services.access import ensure_access_data
from app.services.users import get_user_by_email

SUPPLIER = {
    "name": "Workable", "country": "Spain", "categories": ["ats_software"],
    "monthly_rate": 299.0, "currency": "EUR", "status": "active",
}
INCIDENT = {
    "title": "VPN", "description": "x", "category": "technical_failure",
    "origin": "internal", "branch": "central",
}


@pytest.fixture
def team(client):
    """Los usuarios y notas del BRIEFING. Devuelve la cabecera de cada persona."""
    seed_access.run("Password123")

    def headers(email):
        res = client.post("/auth/login", data={"username": email, "password": "Password123"})
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return {row["email"].split(".")[0]: headers(row["email"]) for row in seed_access.USERS_SEED}


def reports(client, headers) -> dict[str, dict]:
    return {r["department_id"]: r for r in client.get("/internal-reports", headers=headers).json()}


def user_id(name: str) -> str:
    return next(u["id"] for u in users_table.all() if u["email"].startswith(name))


# --- 1 y 2: el rol ---------------------------------------------------------------------------


def test_un_empleado_no_puede_actualizar(client, team, login_as):
    megan_report = reports(client, team["megan"])["dept_sales"]
    employee = login_as("ventas@example.com", department=Department.SALES)
    url = f"/internal-reports/{megan_report['id']}"
    body = {"title": "Cambiado", "body": "x"}
    assert client.get(url, headers=employee).status_code == 200  # es de su departamento
    refused = client.put(url, json=body, headers=employee)
    assert (refused.status_code, refused.json()["detail"]) == (403, "Tu rol no permite esta acción")
    assert client.put(url, json=body, headers=team["megan"]).status_code == 200


@pytest.mark.parametrize(("method", "path"), [
    ("get", "/users"), ("post", "/users"), ("get", "/roles"), ("post", "/roles"), ("get", "/roles/x"),
    ("put", "/roles/x"), ("get", "/departments"), ("post", "/departments"), ("get", "/departments/x"),
    ("put", "/departments/x"), ("patch", "/users/x/assignment"), ("delete", "/users/x"),
    ("get", "/agent/actions"),
])
def test_la_administracion_es_solo_para_admin(client, team, method, path):
    for person in ("javier", "elena"):
        kwargs = {} if method in ("get", "delete") else {"json": {}}
        assert client.request(method, path, headers=team[person], **kwargs).status_code == 403


def test_solo_un_admin_borra(client, team):
    report = reports(client, team["megan"])["dept_sales"]
    url = f"/internal-reports/{report['id']}?confirm=true"
    assert client.delete(url, headers=team["megan"]).status_code == 403
    assert client.delete(url, headers=team["sergio"]).status_code == 204


# --- 3: el departamento ------------------------------------------------------------------------


def test_mismo_rol_y_otro_departamento_no_ve_los_datos(client, team):
    assert set(reports(client, team["javier"])) == {"dept_talent_selection"}
    assert set(reports(client, team["megan"])) == {"dept_sales"}
    assert set(reports(client, team["sergio"])) == {"dept_talent_selection", "dept_sales"}

    megan_report = reports(client, team["megan"])["dept_sales"]
    refused = client.get(f"/internal-reports/{megan_report['id']}", headers=team["javier"])
    assert (refused.status_code, refused.json()["detail"]) == (403, "Este registro es de otro departamento")
    body = {"title": "x", "body": "x", "department_id": "dept_sales"}
    assert client.post("/internal-reports", json=body, headers=team["javier"]).status_code == 403


def test_sin_departamento_no_se_ve_ni_se_crea_nada(client, team, login_as):
    nobody = login_as("nueva@example.com")
    assert client.get("/internal-reports", headers=nobody).json() == []
    assert client.post("/internal-reports", json={"title": "x", "body": "x"}, headers=nobody).status_code == 403
    assert client.post("/api/incidents", json=INCIDENT, headers=nobody).status_code == 403


# --- 4: independencia ----------------------------------------------------------------------------


def test_cambiar_un_eje_no_toca_el_otro(client, team):
    megan = client.patch(
        f"/users/{user_id('megan')}/assignment", json={"department_id": "dept_marketing"}, headers=team["sergio"]
    ).json()
    assert (megan["role_id"], megan["department_id"]) == ("role_supervisor", "dept_marketing")

    javier = client.patch(
        f"/users/{user_id('javier')}/assignment", json={"role_id": "role_employee"}, headers=team["sergio"]
    ).json()
    assert (javier["role_id"], javier["department_id"]) == ("role_employee", "dept_talent_selection")
    # Y se aplica en la siguiente petición, sin volver a iniciar sesión
    assert client.get("/auth/me", headers=team["javier"]).json()["capabilities"] == ["read", "create"]


def test_no_se_puede_quitar_al_ultimo_admin(client, team):
    url = f"/users/{user_id('sergio')}"
    assert client.patch(f"{url}/assignment", json={"role_id": "role_employee"}, headers=team["sergio"]).status_code == 409
    assert client.put(url, json={"is_active": False}, headers=team["sergio"]).status_code == 409
    assert client.delete(f"{url}?confirm=true", headers=team["sergio"]).status_code == 409


def test_asignar_algo_que_no_existe(client, team):
    url = f"/users/{user_id('elena')}/assignment"
    for body in ({"role_id": "role_dios"}, {"department_id": "dept_nada"}, {"role": "admin"}):
        assert client.patch(url, json=body, headers=team["sergio"]).status_code == 422


# --- 5: los permisos viven en un solo sitio ----------------------------------------------------------


def test_ningun_router_compara_roles_por_su_cuenta():
    for path in (Path(__file__).parents[1] / "app" / "routers").glob("*.py"):
        names = {n.attr for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Attribute)}
        assert not names & {"rank", "ADMIN", "SUPERVISOR", "EMPLOYEE"}, path.name


# --- Módulos que ya existían ---------------------------------------------------------------------------


def test_incidencias(client, team, login_as):
    support = login_as("soporte@example.com", department=Department.CUSTOMER_SUPPORT)
    boss = login_as("jefa@example.com", role=Role.SUPERVISOR, department=Department.CUSTOMER_SUPPORT)
    created = client.post("/api/incidents", json=INCIDENT, headers=support).json()
    assert created["department_id"] == "dept_customer_support"
    url = f"/api/incidents/{created['id']}"

    assert client.get("/api/incidents", headers=team["javier"]).json() == []
    assert client.get("/api/incidents/summary", headers=team["javier"]).json()["total"] == 0
    assert client.get(url, headers=team["javier"]).status_code == 403
    move = {"status": "in_progress"}
    assert client.patch(f"{url}/status", json=move, headers=team["javier"]).status_code == 403
    assert client.patch(f"{url}/status", json=move, headers=support).status_code == 403
    assert client.patch(f"{url}/status", json=move, headers=boss).status_code == 200


def test_proveedores_son_de_recursos_humanos(client, team):
    assert client.get("/suppliers", headers=team["megan"]).status_code == 403
    created = client.post("/suppliers", json=SUPPLIER, headers=team["patricia"])
    assert created.status_code == 201
    url = f"/suppliers/{created.json()['id']}"
    assert client.patch(f"{url}/rate", json={"monthly_rate": 1}, headers=team["patricia"]).status_code == 403
    assert client.delete(f"{url}?confirm=true", headers=team["patricia"]).status_code == 403


def test_inventario_segun_la_categoria_del_activo(client, team):
    laptop = {"name": "Portátil", "sku": "X-1", "category": "hardware", "office": "Valencia"}
    notebook = {"name": "Cuaderno", "sku": "X-2", "category": "training_materials", "office": "Valencia"}
    laptop_id = client.post("/inventory/products", json=laptop, headers=team["sergio"]).json()["id"]
    assert client.post("/inventory/products", json=laptop, headers=team["elena"]).status_code == 403
    assert client.post("/inventory/products", json=notebook, headers=team["elena"]).status_code == 201
    assert [a["sku"] for a in client.get("/inventory/products", headers=team["elena"]).json()] == ["X-2"]
    assert client.get(f"/inventory/products/{laptop_id}", headers=team["elena"]).status_code == 403
    order = {"asset_id": laptop_id, "quantity": 1, "supplier": "x", "office": "Valencia"}
    assert client.post("/inventory/orders/inbound", json=order, headers=team["elena"]).status_code == 403


def test_las_rfp_son_de_ventas(client, team):
    assert client.get("/rfp/tickets", headers=team["megan"]).status_code == 200
    for path in ("/rfp/tickets", "/rfp/events"):
        assert client.get(path, headers=team["javier"]).status_code == 403


def test_el_agente_no_ensena_lo_que_la_persona_no_puede_ver(client, team, login_as, monkeypatch, mcp_server):
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["incidents"]}')
    support = login_as("soporte@example.com", department=Department.CUSTOMER_SUPPORT)
    ticket = client.post("/api/incidents", json=INCIDENT, headers=support).json()["id"]

    def ask(headers, question):
        return client.post("/agent/query", json={"question": question}, headers=headers).json()["answer"]

    assert "abierto" in ask(support, f"Estado de {ticket}")
    refused = ask(team["javier"], f"Estado de {ticket}")
    assert "otro departamento" in refused and "abierto" not in refused
    assert "Tickets encontrados: 0" in ask(team["javier"], "¿Qué avisos hay?")


# --- Migración --------------------------------------------------------------------------------------------


def test_los_usuarios_de_antes_se_migran_sin_ganar_permisos(client, register_user):
    for old in ("admin", "manager", "user"):
        user = get_user_by_email(f"{old}@example.com") or {"id": register_user(f"{old}@example.com")}
        users_table.update(lambda doc, old=old: (doc.update(role=old), doc.pop("role_id"), doc.pop("department_id")),
                           lambda doc, uid=user["id"]: doc["id"] == uid)
    ensure_access_data()
    migrated = {u["email"].split("@")[0]: (u["role_id"], u["department_id"]) for u in users_table.all()}
    assert migrated == {
        "admin": ("role_admin", "dept_technology"),
        "manager": ("role_supervisor", None),
        "user": ("role_employee", None),
    }


def test_crear_y_renombrar_un_departamento(client, team):
    created = client.post("/departments", json={"code": "legal", "name": "Legal"}, headers=team["sergio"])
    assert created.status_code == 201
    assert client.post("/departments", json={"code": "legal", "name": "x"}, headers=team["sergio"]).status_code == 409
    url = f"/departments/{created.json()['id']}"
    assert client.put(url, json={"name": "Legal y Compliance"}, headers=team["sergio"]).json()["name"] == "Legal y Compliance"
