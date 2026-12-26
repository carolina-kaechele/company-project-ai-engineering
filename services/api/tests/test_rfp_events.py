"""GET /rfp/events: el SSE tal y como sale por la red, contra un uvicorn real."""
import json
import time
from http.client import HTTPConnection

import pytest
from live_server import live_server

from app.routers import rfp as rfp_router
from app.services.pubsub import pubsub
from app.services.rfp import CHANNEL

NUBESOFT = {"client_name": "NubeSoft", "client_hq": "Miami", "services_requested": ["soporte"]}


@pytest.fixture(scope="module")
def port():
    with live_server() as port:
        yield port


@pytest.fixture
def stream(port, auth_headers):
    """Abre el stream y devuelve (respuesta, función que lee el siguiente frame)."""
    opened = []

    def _open(**headers):
        connection = HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/rfp/events", headers={**auth_headers, **headers})
        response = connection.getresponse()
        opened.append(connection)

        def frame() -> dict[str, str]:
            lines = {}
            while (line := response.readline().decode().rstrip("\n")) != "":
                key, _, value = line.partition(":")
                lines[key] = value.strip()
            return lines

        return response, frame

    yield _open
    for connection in opened:
        connection.close()


def create(client, headers, **changes) -> dict:
    response = client.post("/rfp/tickets", json={**NUBESOFT, **changes}, headers=headers)
    assert response.status_code == 201
    return response.json()


def test_cabeceras_evento_con_nombre_y_payload_del_briefing(client, auth_headers, stream):
    response, frame = stream()
    assert response.status == 200
    assert response.getheader("content-type").startswith("text/event-stream")
    assert response.getheader("cache-control") == "no-cache"
    frame()  # conectado

    ticket = create(client, auth_headers)
    event = frame()
    assert event["event"] == "rfp_ticket_created"
    data = json.loads(event["data"])
    assert set(data) == {
        "ticket_id", "rfp_id", "client_name", "client_hq", "services_requested", "status", "created_at",
    }
    assert data == ticket
    assert (data["client_name"], data["status"]) == ("NubeSoft", "analyzing")
    assert data["ticket_id"].startswith("tkt_") and data["created_at"].endswith("Z")


@pytest.mark.parametrize("headers", [{"Authorization": ""}, {"Authorization": "Bearer falso"}])
def test_sin_un_jwt_valido_no_hay_stream(stream, headers):
    response, _ = stream(**headers)
    assert response.status == 401


def test_al_reconectar_recupera_lo_perdido_sin_repetir(client, auth_headers, stream):
    _, frame = stream()
    frame()
    create(client, auth_headers, client_name="Uno")
    last_id = frame()["id"]

    # Con la conexión caída entran dos tickets
    create(client, auth_headers, client_name="Dos")
    create(client, auth_headers, client_name="Tres")

    _, frame = stream(**{"Last-Event-ID": last_id})
    frame()
    assert [json.loads(frame()["data"])["client_name"] for _ in range(2)] == ["Dos", "Tres"]
    create(client, auth_headers, client_name="Cuatro")
    assert json.loads(frame()["data"])["client_name"] == "Cuatro"


def test_keep_alive_cuando_no_pasa_nada(stream, monkeypatch):
    monkeypatch.setattr(rfp_router, "KEEPALIVE_SECONDS", 0.05)
    _, frame = stream()
    frame()
    assert frame() == {"": "keep-alive"}


def test_el_stream_acaba_cuando_caduca_el_token(stream, monkeypatch):
    monkeypatch.setattr(rfp_router, "token_expiry", lambda token: time.time() + 0.2)
    response, frame = stream()
    frame()
    assert b"rfp_ticket" not in response.read()


def test_al_desconectarse_se_borra_la_suscripcion(client, auth_headers, port, monkeypatch):
    monkeypatch.setattr(rfp_router, "KEEPALIVE_SECONDS", 0.05)
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/rfp/events", headers=auth_headers)
    connection.getresponse().readline()
    before = pubsub.subscribers(CHANNEL)
    assert before >= 1
    connection.sock and connection.sock.close()
    connection.close()
    deadline = time.time() + 3
    while pubsub.subscribers(CHANNEL) >= before and time.time() < deadline:
        time.sleep(0.05)
    assert pubsub.subscribers(CHANNEL) < before


def test_listado_y_validacion(client, auth_headers):
    create(client, auth_headers, client_name="Uno")
    create(client, auth_headers, client_name="Dos", client_hq="Spain", services_requested=["seleccion", "capacitacion"])
    names = [t["client_name"] for t in client.get("/rfp/tickets", headers=auth_headers).json()]
    assert names == ["Dos", "Uno"]
    assert [t["status"] for t in client.get("/rfp/tickets", headers=auth_headers).json()] == ["analizando"] * 2
    for bad in ({"client_hq": "Tokio"}, {"services_requested": []}, {"status": "done"}):
        assert client.post("/rfp/tickets", json={**NUBESOFT, **bad}, headers=auth_headers).status_code == 422
