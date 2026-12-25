"""Ataques de la auditoría de endurecimiento (docs/security/hardening-report.md).

Como en test_owasp.py, cada test es el ataque: falla con el código anterior y pasa con la
corrección. Las dos salidas están en docs/security/evidence/.
"""
import asyncio
import io

import pytest

from app.config import settings
from app.services.users import get_user_by_email

VICTIM = "victima@example.com"
PASSWORD = "Password123"


@pytest.fixture
def victim(register_user, bearer):
    register_user(VICTIM)
    return bearer(VICTIM)


@pytest.fixture
def bearer(client):
    def _bearer(email: str, password: str = PASSWORD) -> dict:
        res = client.post("/auth/login", data={"username": email, "password": password})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return _bearer


def guess(client, path: str = "/auth/login", email: str = VICTIM, password: str = "mal") -> int:
    return client.post(path, data={"username": email, "password": password}).status_code


# --- H1 · Contraseñas por fuerza bruta -----------------------------------------------------


@pytest.mark.parametrize("path", ["/auth/login", "/candidates/login"])
def test_h1_probar_contrasenas_sin_fin_acaba_en_429(client, path):
    codes = [guess(client, path) for _ in range(20)]
    assert codes[:5] == [401] * 5
    assert set(codes[5:]) == {429}


def test_h1_el_429_dice_cuando_volver(client):
    for _ in range(5):
        guess(client)
    res = client.post("/auth/login", data={"username": VICTIM, "password": "mal"})
    assert res.status_code == 429
    assert 0 < int(res.headers["Retry-After"]) <= 15 * 60
    assert res.json()["detail"]


def test_h1_probar_una_contrasena_en_muchas_cuentas_tambien_se_corta(client):
    codes = [guess(client, email=f"persona{n}@example.com") for n in range(40)]
    assert 429 in codes


def test_h1_entrar_bien_no_gasta_intentos(client, register_user):
    register_user(VICTIM)
    assert {guess(client, password=PASSWORD) for _ in range(40)} == {200}


# --- H2 · Inundar un buzón con enlaces de recuperación ----------------------------------------


def test_h2_no_se_puede_inundar_un_buzon(client, register_user, monkeypatch):
    register_user(VICTIM)
    sent = []
    monkeypatch.setattr("app.routers.auth.send_password_reset_email", lambda *a: sent.append(a))
    codes = [client.post("/auth/forgot-password", json={"email": VICTIM}).status_code for _ in range(20)]
    assert len(sent) <= 3
    assert codes[-1] == 429


def test_h2_el_limite_no_delata_si_el_email_existe(client, register_user, monkeypatch):
    monkeypatch.setattr("app.routers.auth.send_password_reset_email", lambda *a: None)
    register_user(VICTIM)

    def codes(email):
        return [client.post("/auth/forgot-password", json={"email": email}).status_code for _ in range(5)]

    assert codes(VICTIM) == codes("nadie@example.com") == [200, 200, 200, 429, 429]


# --- H3 · De una sesión robada a quedarse con la cuenta ---------------------------------------


@pytest.mark.parametrize("change", [{"password": "DelAtacante1"}, {"email": "atacante@example.com"}])
def test_h3_con_solo_el_token_no_se_puede_quedar_la_cuenta(client, victim, change):
    user = get_user_by_email(VICTIM)
    res = client.put(f"/users/{user['id']}", json=change, headers=victim)
    assert res.status_code == 400
    assert get_user_by_email(VICTIM)["hashed_password"] == user["hashed_password"]


def test_h3_con_la_contrasena_actual_si(client, victim, login_ok):
    user = get_user_by_email(VICTIM)
    body = {"password": "OtraClave456", "current_password": PASSWORD}
    assert client.put(f"/users/{user['id']}", json=body, headers=victim).status_code == 200
    assert login_ok(VICTIM, "OtraClave456")


def test_h3_tampoco_adivinando_la_contrasena_actual(client, victim):
    body = {"current_password": "mal", "new_password": "DelAtacante1"}
    codes = [client.post("/auth/change-password", json=body, headers=victim).status_code for _ in range(8)]
    assert codes == [400] * 5 + [429] * 3


# --- H4 · Tumbar la API ---------------------------------------------------------------------------


def test_h4_un_desconocido_no_puede_llenar_la_memoria(client):
    """Sin sesión: el cuerpo se cargaba entero en memoria antes de mirarlo."""
    body = b'{"email": "' + b"a" * 5_000_000 + b'"}'
    headers = {"Content-Type": "application/json"}
    assert client.post("/auth/forgot-password", content=body, headers=headers).status_code == 413


def test_h4_tampoco_sin_declarar_el_tamano(client):
    chunks = (b"a" * 100_000 for _ in range(50))  # chunked: sin Content-Length
    headers = {"Content-Type": "application/json"}
    assert client.post("/auth/forgot-password", content=chunks, headers=headers).status_code == 413


def test_h4_analizar_un_csv_no_para_la_api(client, victim, monkeypatch):
    """Si se analiza en el event loop, nadie más recibe respuesta hasta que acaba."""
    in_loop = []

    def spy(rows):
        try:
            asyncio.get_running_loop()
            in_loop.append(True)
        except RuntimeError:
            in_loop.append(False)
        return {}

    monkeypatch.setattr("app.routers.incidents.analyze_rows", spy)
    monkeypatch.setattr("app.routers.incidents.parse_rows", lambda text: [])
    files = {"file": ("incidencias.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")}
    assert client.post("/api/incidents/analyze", files=files, headers=victim).status_code == 200
    assert in_loop == [False]


# --- Escrituras ----------------------------------------------------------------------------------------


def test_las_escrituras_tienen_limite_y_las_lecturas_no(client, victim):
    codes = [client.post("/suppliers", json={}, headers=victim).status_code for _ in range(70)]
    assert codes[-1] == 429
    assert client.get("/profiles/me", headers=victim).status_code == 200


def test_crear_cuentas_de_candidato_en_serie_se_corta(client):
    codes = [
        client.post(
            "/candidates/register", json={"email": f"c{n}@example.com", "password": PASSWORD, "name": "C"}
        ).status_code
        for n in range(12)
    ]
    assert codes[0] == 201
    assert codes[-1] == 429


# --- Rotación de SECRET_KEY ---------------------------------------------------------------------------

OLD, NEW = settings.SECRET_KEY, "clave-nueva-0123456789-abcdefghijkl"


def test_rotar_la_clave_no_cierra_las_sesiones_abiertas(client, victim, bearer, monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", NEW)
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", OLD)
    assert client.get("/auth/me", headers=victim).status_code == 200  # sesión de antes
    fresh = bearer(VICTIM)

    # Paso final: se retira la antigua. Las sesiones nuevas ya van firmadas con la nueva
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", None)
    assert client.get("/auth/me", headers=fresh).status_code == 200
    assert client.get("/auth/me", headers=victim).status_code == 401


def test_sin_clave_anterior_solo_vale_la_actual(client, victim, monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", NEW)
    assert client.get("/auth/me", headers=victim).status_code == 401
