"""Candidatos y LinkedIn: vincular solo desde el perfil, entrar solo si ya está vinculado."""
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlmodel import Session, select

from app import database, seed_candidates
from app.access_catalog import Department
from app.audit_models import AuditEntry
from app.config import settings
from app.database import federated_identities_table, oauth_states_table, profiles_table, users_table
from app.services import federated, linkedin
from app.services.users import get_user_by_email

ALEX, JORDAN = "candidate.linked@nexova.example", "candidate.unlinked@nexova.example"
REDIRECT = "http://localhost:3001/auth/callback/linkedin"


@pytest.fixture(autouse=True)
def fake_linkedin(monkeypatch):
    """LinkedIn simulado en la red: `code` es el id de la persona. Registra las peticiones."""
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_ID", "id")
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_SECRET", "secreto")
    monkeypatch.setattr(settings, "OAUTH_REDIRECT_URI", REDIRECT)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/accessToken"):
            form = parse_qs(request.content.decode())
            if form["code"] == ["caducado"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": f"token-{form['code'][0]}"})
        subject = request.headers["authorization"].removeprefix("Bearer token-")
        return httpx.Response(200, json={"sub": subject, "email": f"{subject}@linkedin.example"})

    client = httpx.Client
    monkeypatch.setattr(
        linkedin.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    return requests


@pytest.fixture
def candidates(client):
    """Cabeceras de Alex (vinculado) y Jordan (sin vincular)."""
    seed_candidates.run("Password123")

    def headers(email):
        res = client.post("/candidates/login", data={"username": email, "password": "Password123"})
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return {"alex": headers(ALEX), "jordan": headers(JORDAN)}


def go(client, path, code, headers=None, **changes):
    """El flujo entero: empezar, volver de LinkedIn y terminar."""
    start = client.post(f"/candidates/{path}/start", headers=headers).json()
    body = {"code": code, "state": start["state"], "redirect_uri": REDIRECT, **changes}
    return client.post(f"/candidates/{path}/callback", json=body, headers=headers)


def login(client, code, **changes):
    return go(client, "login/linkedin", code, **changes)


def link(client, headers, code, **changes):
    return go(client, "me/linkedin", code, headers, **changes)


def events() -> list[tuple[str, str]]:
    with Session(database.engine) as session:
        rows = session.exec(select(AuditEntry).where(AuditEntry.action.startswith("federated_")))
        return [(row.action, row.actor_id) for row in rows]


# --- Entrar -------------------------------------------------------------------------------------


def test_linkedin_sin_vincular_se_rechaza_y_no_crea_nada(client, candidates):
    before = (len(users_table), len(profiles_table), len(federated_identities_table))
    refused = login(client, "li-sub-unknown-999")
    assert (refused.status_code, refused.json()["code"]) == (403, "linkedin_not_linked")
    assert "Regístrate primero" in refused.json()["detail"]
    assert (len(users_table), len(profiles_table), len(federated_identities_table)) == before
    assert events() == [("federated_login_rejected", "unknown")]


def test_un_email_que_coincide_no_basta_para_entrar(client, candidates, monkeypatch):
    """LinkedIn dice que el email es el de Jordan, pero Jordan nunca lo vinculó."""
    monkeypatch.setattr(linkedin, "fetch_identity", lambda code: linkedin.Identity("li-otro", JORDAN))
    assert login(client, "x").status_code == 403


def test_linkedin_vinculado_entra_con_una_sesion_igual_que_la_normal(client, candidates):
    session = login(client, "li-sub-alex-001")
    assert session.status_code == 200
    headers = {"Authorization": f"Bearer {session.json()['access_token']}"}
    assert client.get("/candidates/me", headers=headers).json()["email"] == ALEX
    assert events() == [("federated_login_success", get_user_by_email(ALEX)["id"])]

    # Cambiar la contraseña la invalida, como a cualquier otra
    users_table.update({"token_version": 1}, lambda u: u["email"] == ALEX)
    assert client.get("/candidates/me", headers=headers).status_code == 401


# --- Vincular y desvincular ---------------------------------------------------------------------------


def test_vincular_desde_el_perfil_y_despues_entrar(client, candidates):
    linked = link(client, candidates["jordan"], "li-jordan")
    assert linked.status_code == 200
    assert linked.json()["provider"] == "linkedin"
    assert login(client, "li-jordan").status_code == 200
    assert [e[0] for e in events()] == ["federated_link", "federated_login_success"]
    # Solo lo imprescindible: ningún token de LinkedIn
    stored = dict(federated_identities_table.all()[-1])
    assert set(stored) == {"user_id", "provider", "provider_user_id", "email_at_link_time", "linked_at"}


def test_sin_sesion_no_se_puede_vincular(client):
    assert client.post("/candidates/me/linkedin/start").status_code == 401
    assert client.post("/candidates/me/linkedin/callback", json={}).status_code == 401


def test_un_linkedin_no_puede_ser_de_dos_cuentas(client, candidates):
    refused = link(client, candidates["jordan"], "li-sub-alex-001")
    assert (refused.status_code, refused.json()["code"]) == (409, "already_linked")
    assert client.get("/candidates/me", headers=candidates["jordan"]).json()["linked_providers"] == []


def test_desvincular(client, candidates):
    assert client.delete("/candidates/me/linkedin", headers=candidates["alex"]).status_code == 204
    assert login(client, "li-sub-alex-001").status_code == 403
    assert [e[0] for e in events()] == ["federated_unlink", "federated_login_rejected"]
    # Queda libre para vincularlo otra vez
    assert link(client, candidates["jordan"], "li-sub-alex-001").status_code == 200


def test_no_se_puede_desvincular_la_unica_forma_de_entrar(client, candidates):
    users_table.update({"hashed_password": None}, lambda u: u["email"] == ALEX)
    assert client.get("/candidates/me", headers=candidates["alex"]).json()["has_password"] is False
    refused = client.delete("/candidates/me/linkedin", headers=candidates["alex"])
    assert (refused.status_code, refused.json()["code"]) == (409, "last_access_method")
    # Y sin contraseña no se entra con ninguna
    form = {"username": ALEX, "password": "nexova-dummy-password"}
    assert client.post("/candidates/login", data=form).status_code == 401


# --- OAuth ----------------------------------------------------------------------------------------------


def test_la_url_de_linkedin_lleva_state_y_redirect_uri(client):
    start = client.post("/candidates/login/linkedin/start").json()
    query = parse_qs(urlparse(start["authorization_url"]).query)
    assert query["state"] == [start["state"]] and query["redirect_uri"] == [REDIRECT]
    assert start["state"] not in str(oauth_states_table.all())  # se guarda su hash


def test_state_y_redirect_uri_se_validan_antes_de_llamar_a_linkedin(client, candidates, fake_linkedin):
    assert login(client, "li-sub-alex-001", state="inventado").json()["code"] == "invalid_state"
    bad = login(client, "li-sub-alex-001", redirect_uri="https://malo.example/callback")
    assert (bad.status_code, bad.json()["code"]) == (400, "invalid_redirect_uri")
    assert fake_linkedin == []


def test_un_state_vale_una_vez_y_solo_para_su_flujo_y_su_persona(client, candidates):
    def finish(path, state, headers=None):
        body = {"code": "li-x", "state": state, "redirect_uri": REDIRECT}
        return client.post(f"/candidates/{path}/callback", json=body, headers=headers).json().get("code")

    login_state = client.post("/candidates/login/linkedin/start").json()["state"]
    assert finish("me/linkedin", login_state, candidates["jordan"]) == "invalid_state"
    assert finish("login/linkedin", login_state) == "invalid_state"  # ya gastado

    alex_state = client.post("/candidates/me/linkedin/start", headers=candidates["alex"]).json()["state"]
    assert finish("me/linkedin", alex_state, candidates["jordan"]) == "invalid_state"


def test_un_state_caduca(client, candidates):
    state = federated.new_state("login")
    oauth_states_table.update({"expires_at": "2020-01-01T00:00:00+00:00"})
    assert federated.consume_state(state, "login") is False


def test_si_linkedin_falla_no_hay_detalles(client, candidates):
    failed = login(client, "caducado")
    assert (failed.status_code, failed.json()["code"]) == (502, "linkedin_failed")
    assert "invalid_grant" not in failed.text and "secreto" not in failed.text


def test_sin_configurar_responde_503(client, monkeypatch):
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_ID", None)
    assert client.post("/candidates/login/linkedin/start").status_code == 503


# --- Candidatos y personal, separados ----------------------------------------------------------------------


def test_un_candidato_no_entra_en_el_backoffice(client, candidates, auth_headers):
    form = {"username": ALEX, "password": "Password123"}
    assert client.post("/auth/login", data=form).status_code == 401
    for method, path in (
        ("get", "/auth/me"), ("get", "/api/incidents"), ("get", "/inventory/products"), ("get", "/suppliers"),
        ("get", "/internal-reports"), ("get", "/audit"), ("get", "/profiles/me"), ("get", "/candidates"),
    ):
        assert client.request(method, path, headers=candidates["alex"]).status_code == 403, path
    question = {"question": "¿Qué tarifa hay?"}
    assert client.post("/agent/query", json=question, headers=candidates["alex"]).status_code == 403
    assert client.post("/chat/sessions", json={"client_id": "x"}, headers=candidates["alex"]).status_code == 403
    # Tampoco aparece entre los usuarios, ni se le puede dar un rol
    alex = get_user_by_email(ALEX)["id"]
    assert alex not in {u["id"] for u in client.get("/users", headers=auth_headers).json()}
    role = {"role_id": "role_admin"}
    assert client.patch(f"/users/{alex}/assignment", json=role, headers=auth_headers).status_code == 404


def test_el_personal_no_puede_vincular_linkedin(client, auth_headers):
    assert client.post("/candidates/me/linkedin/start", headers=auth_headers).status_code == 403


def test_registro(client):
    body = {"email": "nuevo@example.com", "password": "Password123", "name": "Sam Ortiz"}
    created = client.post("/candidates/register", json=body)
    assert created.status_code == 201
    headers = {"Authorization": f"Bearer {created.json()['access_token']}"}
    me = client.get("/candidates/me", headers=headers).json()
    assert (me["name"], me["has_password"], me["linked_providers"]) == ("Sam Ortiz", True, [])
    assert client.post("/candidates/register", json=body).status_code == 409


def test_ver_un_perfil_deja_rastro(client, candidates, login_as):
    talent = login_as("seleccion@example.com", department=Department.TALENT_SELECTION)
    [alex, _] = client.get("/candidates", headers=talent).json()
    assert set(alex) == {"id", "name"}
    assert client.get(f"/candidates/{alex['id']}", headers=talent).json()["email"] == ALEX
    with Session(database.engine) as session:
        views = session.exec(select(AuditEntry).where(AuditEntry.action == "candidate.profile_viewed")).all()
    assert [(v.actor_name, v.resource_id) for v in views] == [("seleccion@example.com", alex["id"])]
    sales = login_as("ventas@example.com", department=Department.SALES)
    assert client.get(f"/candidates/{alex['id']}", headers=sales).status_code == 403
