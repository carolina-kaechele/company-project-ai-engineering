"""Servidor MCP (mcps/company-tools) de verdad, contra esta API. Protocolo a pelo con httpx,
como lo haría cualquier cliente."""
import json
import time

import httpx
import pytest

from app.access_catalog import Department, Role
from app.agent import nodes, planner, tools
from app.config import settings
from app.database import incidents_table
from app.services import oauth
from app.services.users import get_user_by_email

TICKET = {
    "title": "VPN caída", "description": "Sin acceso desde Miami", "category": "technical_failure",
    "origin": "internal", "branch": "miami_office",
}
ALL = list(oauth.SCOPES)


@pytest.fixture
def token(register_user):
    """Token MCP de una persona nueva, como los que da el emisor."""
    def _token(scopes=ALL, email="soporte@example.com", role=Role.ADMIN, department=Department.CUSTOMER_SUPPORT):
        if get_user_by_email(email) is None:
            register_user(email, role=role, department=department)
        return oauth.mcp_token(get_user_by_email(email), "cliente-de-prueba", scopes)

    return _token


def rpc(method: str, params: dict | None = None, token: str | None = None) -> httpx.Response:
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return httpx.post(settings.MCP_URL, json=body, headers=headers, timeout=15)


def call(name: str, arguments: dict, token: str) -> dict:
    """El resultado, o {"code", "message"} si la tool falla."""
    result = rpc("tools/call", {"name": name, "arguments": arguments}, token).json()["result"]
    if result.get("isError"):
        return json.loads(result["content"][0]["text"])
    return result["structuredContent"]


# --- Autenticación ------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["tools/list", "tools/call", "initialize"])
def test_sin_token_no_se_lista_ni_se_ejecuta_nada(mcp_server, method):
    response = rpc(method)
    assert response.status_code == 401
    assert response.json()["error"] == "missing_auth_header"
    # Dice dónde está el emisor (RFC 9728)
    assert "/.well-known/oauth-protected-resource" in response.headers["WWW-Authenticate"]


def test_un_token_falso_caducado_o_de_otra_api_no_sirve(mcp_server, client, token, register_user):
    good = token()
    forged = good.rsplit(".", 1)[0] + "." + "A" * 86
    expired = oauth.mcp_token(get_user_by_email("soporte@example.com"), "x", ALL, minutes=-5)
    session = client.post(
        "/auth/login", data={"username": "soporte@example.com", "password": "Password123"}
    ).json()["access_token"]
    for bad in (forged, expired, session):
        assert rpc("tools/list", token=bad).status_code == 401
    assert rpc("tools/list", token=good).status_code == 200


def test_un_token_para_otro_destinatario_no_sirve(mcp_server, token, monkeypatch):
    monkeypatch.setattr(settings, "MCP_RESOURCE", "https://otro.example.com/mcp")
    response = rpc("tools/list", token=token())
    assert (response.status_code, response.json()["error"]) == (401, "invalid_audience")


def test_metadatos_del_recurso(mcp_server):
    url = settings.MCP_URL.replace("/mcp", "/.well-known/oauth-protected-resource/mcp")
    metadata = httpx.get(url).json()
    assert metadata["authorization_servers"] == [settings.OAUTH_ISSUER]
    assert set(metadata["scopes_supported"]) == set(oauth.SCOPES)


# --- Discovery --------------------------------------------------------------------------------


def test_discovery_explica_cada_tool(mcp_server, token):
    listed = {t["name"]: t for t in rpc("tools/list", token=token()).json()["result"]["tools"]}
    assert set(listed) == {"tickets_search", "tickets_create", "tickets_update_status", "inventory_query"}
    for tool in listed.values():
        assert "Scope:" in tool["description"] and "Errores:" in tool["description"]
        assert tool["inputSchema"]["properties"] and tool["outputSchema"]["properties"]
    assert listed["inventory_query"]["annotations"]["readOnlyHint"] is True
    # Los valores de dominio son los de la API, no una copia que se pueda quedar atrás
    schema = listed["tickets_create"]["inputSchema"]
    assert "client_complaint" in json.dumps(schema) and "valencia_operations" in json.dumps(schema)


# --- Tickets --------------------------------------------------------------------------------------


def test_crear_consultar_y_cambiar_de_estado(mcp_server, token, client, admin_headers):
    who = token()
    created = call("tickets_create", TICKET, who)
    assert created["status"] == "open"
    # Está en el gestor de verdad
    assert incidents_table.all()[0]["title"] == TICKET["title"]

    moved = call("tickets_update_status", {"ticket_id": created["ticket_id"], "status": "in_progress"}, who)
    assert moved["status"] == "in_progress"
    [found] = call("tickets_search", {"ticket_id": created["ticket_id"]}, who)["tickets"]
    assert found["status"] == "in_progress"
    assert "title" not in found and "description" not in found

    # Y en el registro de auditoría consta el cliente que lo hizo
    entries = client.get("/audit", headers=admin_headers).text
    assert "mcp:cliente-de-prueba" in entries


def test_cada_fallo_tiene_su_codigo(mcp_server, token):
    who = token()
    ticket = call("tickets_create", {**TICKET, "category": "client_complaint"}, who)["ticket_id"]

    def move(status, ticket_id=ticket, **extra):
        return call("tickets_update_status", {"ticket_id": ticket_id, "status": status, **extra}, who)

    assert move("open")["code"] == "invalid_transition"
    assert move("in_progress")["status"] == "in_progress"
    assert move("resolved")["code"] == "confirmation_required"
    assert move("resolved", confirmed=True)["status"] == "resolved"
    assert move("in_progress", ticket_id="NXV-999999")["code"] == "not_found"
    assert move("borrado")["code"] == "validation_error"
    assert call("tickets_create", {**TICKET, "branch": "lisboa"}, who)["code"] == "validation_error"


def test_un_token_de_lectura_no_escribe(mcp_server, token):
    reader = token(["tickets:read"])
    assert call("tickets_search", {}, reader)["total"] == 0
    assert call("tickets_create", TICKET, reader)["code"] == "insufficient_scope"
    assert call("inventory_query", {}, reader)["code"] == "insufficient_scope"
    assert incidents_table.all() == []


def test_se_aplica_el_departamento_de_la_persona(mcp_server, token):
    ticket = call("tickets_create", TICKET, token())["ticket_id"]
    other = token(email="ventas@example.com", role=Role.SUPERVISOR, department=Department.SALES)
    assert call("tickets_search", {"ticket_id": ticket}, other)["code"] == "forbidden"
    assert call("tickets_search", {}, other)["total"] == 0


# --- Inventario ------------------------------------------------------------------------------------


@pytest.fixture
def product(client, admin_headers):
    body = {"name": "Portátil Dell", "sku": "HW-001", "category": "hardware", "office": "Miami"}
    assert client.post("/inventory/products", json=body, headers=admin_headers).status_code == 201


def test_inventario_se_consulta(mcp_server, token, product):
    found = call("inventory_query", {"product": "portátiles", "office": "Miami"}, token())
    assert [p["sku"] for p in found["products"]] == ["HW-001"]
    assert found["products"][0]["current_stock"] == 0


@pytest.mark.parametrize("operation", ["create", "update", "delete", "outbound"])
def test_inventario_rechaza_escribir(mcp_server, token, product, operation):
    refused = call("inventory_query", {"operation": operation, "product": "HW-001"}, token())
    assert refused["code"] == "inventory_read_only"
    assert "solo lectura" in refused["message"]


def test_aunque_el_servidor_mcp_quisiera_la_api_no_le_deja_escribir(client, token):
    """Segunda barrera: el token que recibe el servidor MCP solo abre las rutas de su scope."""
    server = {"client_id": oauth.EXCHANGE_CLIENT}
    delegated = oauth.exchange(server, token(), "inventory:read")["access_token"]
    headers = {"Authorization": f"Bearer {delegated}"}
    assert client.get("/inventory/products", headers=headers).status_code == 200
    for method, path in [
        ("POST", "/inventory/products"), ("POST", "/inventory/orders/inbound"), ("GET", "/inventory/orders"),
        ("GET", "/api/incidents"), ("GET", "/users"), ("DELETE", "/suppliers/1"), ("GET", "/auth/me"),
    ]:
        assert client.request(method, path, headers=headers).status_code == 403, path


# --- Registro ----------------------------------------------------------------------------------------


def test_cada_llamada_queda_en_el_log_sin_sus_argumentos(mcp_server, token):
    call("tickets_create", {**TICKET, "title": "Texto privado"}, token())
    call("inventory_query", {"operation": "delete"}, token())
    time.sleep(0.3)
    text = mcp_server.read_text(encoding="utf-8")
    lines = [json.loads(line[line.index("{"):]) for line in text.splitlines() if '"tool"' in line]
    last = [(line["client"], line["tool"], line["result"]) for line in lines[-2:]]
    assert last == [
        ("cliente-de-prueba", "tickets_create", "ok"),
        ("cliente-de-prueba", "inventory_query", "inventory_read_only"),
    ]
    assert "Texto privado" not in text


# --- Emisor --------------------------------------------------------------------------------------------


def ask_token(client, **data):
    return client.post("/oauth/token", data={"grant_type": "client_credentials", **data})


def test_el_emisor_da_solo_los_scopes_del_cliente(client, register_user):
    user_id = register_user("bot@example.com", department=Department.CUSTOMER_SUPPORT)
    secret = oauth.save_client("bot", ["tickets:read"], user_id)
    ok = ask_token(client, client_id="bot", client_secret=secret)
    assert ok.json()["scope"] == "tickets:read"
    # El token MCP no vale como sesión en esta API
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"}).status_code == 401

    more = ask_token(client, client_id="bot", client_secret=secret, scope="tickets:write")
    assert (more.status_code, more.json()["error"]) == (400, "invalid_scope")
    wrong = ask_token(client, client_id="bot", client_secret="otro")
    assert (wrong.status_code, wrong.json()["error"]) == (401, "invalid_client")
    # Ni puede hacerse pasar por el servidor MCP
    swap = client.post("/oauth/token", data={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": "bot",
        "client_secret": secret, "subject_token": ok.json()["access_token"],
    })
    assert swap.json()["error"] == "unauthorized_client"


def test_desactivar_a_la_persona_corta_a_sus_clientes(mcp_server, token, client, admin_headers):
    who = token(email="baja@example.com", role=Role.EMPLOYEE)
    user_id = get_user_by_email("baja@example.com")["id"]
    client.put(f"/users/{user_id}", json={"is_active": False}, headers=admin_headers)
    assert call("tickets_search", {}, who)["code"] == "forbidden"


def test_jwks_no_publica_la_clave_privada(client):
    [key] = client.get("/oauth/jwks").json()["keys"]
    assert "d" not in key and key["alg"] == "ES256"


# --- El agente es un cliente más ---------------------------------------------------------------------


def test_el_agente_consulta_por_el_servidor_mcp(mcp_server, client, auth_headers, token, monkeypatch):
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["incidents"]}')
    ticket = call("tickets_create", TICKET, token())["ticket_id"]
    answer = client.post("/agent/query", json={"question": f"Estado de la incidencia {ticket}"}, headers=auth_headers)
    assert "abierto" in answer.json()["answer"]
    time.sleep(0.3)
    assert '"client": "nexova-agent"' in mcp_server.read_text(encoding="utf-8")


def test_con_el_servidor_mcp_parado_el_agente_lo_dice(client, auth_headers, monkeypatch):
    """No hay un segundo camino: sin servidor MCP no hay dato, y no se inventa."""
    monkeypatch.setattr(settings, "MCP_URL", "http://127.0.0.1:9/mcp")
    answer = client.post("/agent/query", json={"question": "Estado del ticket 82"}, headers=auth_headers)
    assert "No he podido confirmar el estado" in answer.json()["answer"]


def test_el_agente_no_importa_los_servicios():
    for module in (tools, nodes):
        services = {
            name for name, value in vars(module).items()
            if getattr(value, "__module__", "").startswith(("app.services.incidents", "app.services.inventory"))
        }
        assert services == set()
