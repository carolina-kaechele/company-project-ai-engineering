"""WS /chat/ws/{session_id} contra un uvicorn real. El modelo se sustituye por uno que
escribe palabra a palabra y registra cuántas ha llegado a producir."""
import json
import threading
import time

import pytest
from live_server import live_server
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from app.agent import nodes, planner
from app.agent.graph import get_graph

LONG_ANSWER = [f"palabra{n} " for n in range(200)]


@pytest.fixture(scope="module")
def port():
    with live_server() as port:
        yield port


class FakeModel:
    """`gate` permite parar el modelo a mitad de respuesta, sin depender de tiempos."""

    def __init__(self) -> None:
        self.produced: list[str] = []
        self.questions: list[str] = []
        self.closed = threading.Event()
        self.pause_at: int | None = None
        self.gate = threading.Event()

    def stream(self, question, _context, **_):
        self.questions.append(question)
        words = LONG_ANSWER if "larga" in question else ["Sobre ", "la ", "factura."]
        try:
            for index, word in enumerate(words):
                if "larga" in question and index == self.pause_at:
                    self.gate.wait(5)
                self.produced.append(word)
                yield word
        finally:
            self.closed.set()


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["rag"]}')
    monkeypatch.setattr(nodes.rag, "retrieve", lambda q: [{"text": "contexto"}])
    monkeypatch.setattr(nodes.rag, "stream_answer", fake.stream)
    yield fake
    fake.gate.set()


@pytest.fixture
def session_id(client, auth_headers):
    response = client.post("/chat/sessions", json={"client_id": "cloudbase"}, headers=auth_headers)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"session_id", "agent_id", "user_id", "client_id", "status", "created_at"}
    assert (body["agent_id"], body["status"]) == ("first_line_support", "active")
    return body["session_id"]


class Chat:
    def __init__(self, port, session_id, headers):
        self.session_id = session_id
        self.socket = connect(f"ws://127.0.0.1:{port}/chat/ws/{session_id}", legacy=True)
        self.socket.send(json.dumps(
            {"event": "auth", "data": {"token": headers["Authorization"].removeprefix("Bearer ")}}
        ))

    def send(self, event, **data):
        self.socket.send(json.dumps({"event": event, "data": {"session_id": self.session_id, **data}}))

    def next(self) -> dict:
        return json.loads(self.socket.recv(timeout=5))

    def until(self, name) -> list[dict]:
        events = [self.next()]
        while events[-1]["event"] != name:
            events.append(self.next())
        return events


@pytest.fixture
def open_chat(port, session_id, auth_headers):
    chats = []

    def _open(headers=auth_headers):
        chats.append(Chat(port, session_id, headers))
        return chats[-1]

    yield _open
    for chat in chats:
        chat.socket.close()


def tokens(events):
    return [e["data"] for e in events if e["event"] == "token_chunk"]


def test_contrato_y_tokens_segun_se_generan(open_chat, model, session_id):
    chat = open_chat()
    assert chat.next() == {"event": "session_snapshot", "data": {
        "session_id": session_id, "status": "active", "messages": [],
    }}
    model.pause_at = 3
    chat.send("user_message", text="Dame la respuesta larga")
    events = [chat.next() for _ in range(4)]
    assert events[0]["event"] == "user_message"
    # Tres tokens entregados con el modelo aún parado: no se espera a la respuesta completa
    assert [t["sequence"] for t in tokens(events)] == [1, 2, 3]
    assert set(events[1]["data"]) == {"session_id", "message_id", "token", "sequence"}
    assert len(model.produced) == 3

    model.gate.set()
    rest = chat.until("generation_completed")
    assert rest[-1]["data"] == {"session_id": session_id, "message_id": events[1]["data"]["message_id"]}
    assert "".join(t["token"] for t in tokens(events + rest)) == "".join(LONG_ANSWER)


def test_interrumpir_aborta_el_modelo_y_abre_un_turno_nuevo(open_chat, model, session_id):
    chat = open_chat()
    chat.next()
    model.pause_at = 5
    chat.send("user_message", text="Dame la respuesta larga")
    first = tokens([chat.next() for _ in range(6)])

    chat.send("interrupt_requested", new_input="en realidad mi pregunta era sobre la factura")
    interrupted = chat.next()
    assert interrupted == {"event": "generation_interrupted", "data": {
        "session_id": session_id, "message_id": first[0]["message_id"], "status": "interrupted",
    }}
    model.gate.set()
    events = chat.until("generation_completed")

    # Ni un token más del turno abortado, y el nuevo es otro mensaje
    assert {t["message_id"] for t in tokens(events)} == {events[-1]["data"]["message_id"]}
    assert first[0]["message_id"] != events[-1]["data"]["message_id"]
    # Aborta de verdad: el modelo se cerró tras 5 o 6 palabras de 200
    assert model.closed.wait(2)
    assert sum(word in LONG_ANSWER for word in model.produced) <= 6
    assert model.questions[-1] == "en realidad mi pregunta era sobre la factura"

    # El parcial se conserva
    _, partial, _, answer = open_chat().next()["data"]["messages"]
    assert (partial["status"], partial["text"]) == ("interrupted", "".join(LONG_ANSWER[:5]))
    assert (answer["status"], answer["text"]) == ("completed", "Sobre la factura.")


def test_parar_sin_preguntar_otra_cosa(open_chat, model):
    chat = open_chat()
    chat.next()
    model.pause_at = 1
    chat.send("user_message", text="Dame la respuesta larga")
    chat.next(), chat.next()
    chat.send("interrupt_requested", new_input="")
    assert chat.next()["event"] == "generation_interrupted"
    assert open_chat().next()["data"]["status"] == "interrupted"


def test_reconectar_a_media_respuesta_restaura_el_hilo_sin_huecos(open_chat, model, session_id):
    chat = open_chat()
    chat.next()
    model.pause_at = 4
    chat.send("user_message", text="Dame la respuesta larga")
    [chat.next() for _ in range(5)]
    chat.socket.close()

    again = open_chat()
    question, partial = again.next()["data"]["messages"]
    assert question["text"] == "Dame la respuesta larga"
    assert (partial["text"], partial["status"]) == ("".join(LONG_ANSWER[:4]), "streaming")
    model.gate.set()
    rest = again.until("generation_completed")
    assert partial["text"] + "".join(t["token"] for t in tokens(rest)) == "".join(LONG_ANSWER)
    # El mismo id es el hilo de LangGraph
    state = get_graph().get_state({"configurable": {"thread_id": session_id}})
    assert state.values["question"] == "Dame la respuesta larga"


def test_dos_clientes_comparten_una_sola_generacion(open_chat, model):
    first, second = open_chat(), open_chat()
    first.next(), second.next()
    first.send("user_message", text="Hola, ¿y la factura?")
    assert first.until("generation_completed") == second.until("generation_completed")
    assert len(model.questions) == 1


def test_un_fallo_del_agente_se_avisa_sin_detalles(open_chat, model, monkeypatch):
    def broken(_question):
        raise ConnectionError("qdrant://localhost refused")

    monkeypatch.setattr(nodes.rag, "retrieve", broken)
    chat = open_chat()
    chat.next()
    chat.send("user_message", text="Hola, ¿y la factura?")
    failed = chat.until("generation_failed")[-1]
    assert "qdrant" not in json.dumps(failed)


def test_mensaje_con_respuesta_en_curso_o_no_valido(open_chat, model):
    chat = open_chat()
    chat.next()
    model.pause_at = 0
    chat.send("user_message", text="Dame la respuesta larga")
    chat.next()
    chat.send("user_message", text="otra")
    assert chat.next()["data"]["code"] == "busy"
    chat.send("user_message", text="   ")
    assert chat.next()["data"]["code"] == "invalid_event"
    chat.socket.send(json.dumps({"event": "user_message", "data": {"session_id": "chat_9999", "text": "x"}}))
    assert chat.next()["data"]["code"] == "wrong_session"


def close_code(url, first_frame=None, **kwargs) -> int:
    with connect(url, **kwargs) as socket:
        if first_frame:
            socket.send(first_frame)
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
    return closed.value.rcvd.code


def test_sin_jwt_valido_se_cierra_antes_de_cualquier_evento(port, session_id):
    url = f"ws://127.0.0.1:{port}/chat/ws/{session_id}"
    assert close_code(f"{url}?token=falso") == 4401
    assert close_code(url, '{"event": "auth", "data": {"token": "falso"}}') == 4401
    assert close_code(url, '{"event": "user_message", "data": {}}') == 4401
    assert close_code(url, "[]") == 4401


def test_la_conversacion_de_otra_persona_no_existe(client, port, session_id, register_user):
    register_user("otra@example.com")
    login = client.post("/auth/login", data={"username": "otra@example.com", "password": "Password123"})
    url = f"ws://127.0.0.1:{port}/chat/ws/{{}}?token={login.json()['access_token']}"
    assert close_code(url.format(session_id)) == 4404
    assert close_code(url.format("chat_9999")) == 4404


def test_origen_desconocido_rechazado(port, session_id):
    with pytest.raises(Exception, match="403"):
        connect(f"ws://127.0.0.1:{port}/chat/ws/{session_id}", origin="https://malo.example")


def test_el_socket_se_cierra_al_caducar_el_token(port, session_id, auth_headers, monkeypatch):
    from app.routers import chat as chat_router

    monkeypatch.setattr(chat_router, "token_expiry", lambda token: time.time() + 0.2)
    token = auth_headers["Authorization"].removeprefix("Bearer ")
    with connect(f"ws://127.0.0.1:{port}/chat/ws/{session_id}?token={token}") as socket:
        assert json.loads(socket.recv())["event"] == "session_snapshot"
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
    assert closed.value.rcvd.code == 4401
