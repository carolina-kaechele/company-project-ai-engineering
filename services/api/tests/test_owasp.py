"""Ataques de la auditoría OWASP Top 10 (docs/security/owasp-top10-report.md).

Cada test es el ataque: falla contra el código anterior y pasa con la corrección. La salida
de las dos ejecuciones está en docs/security/evidence/.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parents[1]
EXAMPLE_KEY = "cambia-esto"  # la que traía services/api/.env.example


def start_with_key(key: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "SECRET_KEY": key, "DATABASE_URL": "sqlite://"}
    return subprocess.run(
        [sys.executable, "-c", "import app.config"], cwd=API_DIR, env=env, capture_output=True, text=True
    )


# --- C1 · A02 Fallos criptográficos --------------------------------------------------


@pytest.mark.parametrize("key", [EXAMPLE_KEY, "", "corta", "a" * 64])
def test_c1_la_api_no_arranca_con_una_clave_de_firma_adivinable(key):
    """Con la clave del ejemplo, que es pública, cualquiera firma un token de otra persona."""
    result = start_with_key(key)
    assert result.returncode != 0
    assert key == "" or key not in result.stderr  # el error no repite la clave


def test_c1_una_clave_generada_si_vale():
    assert start_with_key("3f1c9a77e5b2480d9c6e1f0a8b4d7c2e").returncode == 0


# --- C2 · A01 Control de acceso roto ---------------------------------------------------


def test_c2_un_desconocido_no_puede_crearse_una_cuenta(client):
    """El alta pública daba acceso a todo el panel: clientes, proveedores e inventario."""
    attacker = {"email": "atacante@example.com", "password": "Password123"}
    assert client.post("/users", json=attacker).status_code == 401
    login = client.post("/auth/login", data={"username": attacker["email"], "password": attacker["password"]})
    assert login.status_code == 401


# --- C3 · A01 Control de acceso roto ---------------------------------------------------


def test_c3_nadie_descarga_el_analisis_de_otra_persona(client, auth_headers, register_user):
    csv = (REPO_ROOT / "scripts" / "incidents-nexova.csv").read_bytes()
    uploaded = client.post(
        "/api/incidents/analyze", files={"file": ("incidencias.csv", csv, "text/csv")}, headers=auth_headers
    )
    assert uploaded.status_code == 200

    register_user("otra@example.com")
    login = client.post("/auth/login", data={"username": "otra@example.com", "password": "Password123"})
    other = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/incidents/results/export", headers=other).status_code == 404
    assert client.get("/api/incidents/results/export", headers=auth_headers).status_code == 200


# --- C4 · A07 Fallos de autenticación ----------------------------------------------------


def test_c4_cambiar_la_contrasena_echa_a_quien_robo_la_sesion(client, auth_headers):
    changed = client.post(
        "/auth/change-password",
        json={"current_password": "Password123", "new_password": "NuevaClave456"},
        headers=auth_headers,
    )
    assert changed.status_code == 200
    assert client.get("/auth/me", headers=auth_headers).status_code == 401  # el token robado
    # Quien la ha cambiado sigue dentro, con el token nuevo
    renewed = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert client.get("/auth/me", headers=renewed).status_code == 200


# --- C5 · A05 Configuración de seguridad incorrecta -----------------------------------------


def test_c5_qdrant_no_se_publica_en_internet():
    """Qdrant no tiene contraseña, y Docker publica los puertos saltándose ufw."""
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for port in compose["services"]["qdrant"]["ports"]:
        assert re.match(r"^127\.0\.0\.1:", port)


# --- Cabeceras (A05) ---------------------------------------------------------------------


def test_cabeceras_de_seguridad_tambien_en_los_errores(client):
    for response in (client.get("/api/health"), client.get("/auth/me")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
