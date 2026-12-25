"""POST /agent/query y GET /agent/runs/{run_id}. El pipeline RAG se sustituye."""
import pytest

from app.agent import nodes, planner


@pytest.fixture(autouse=True)
def fake_rag(monkeypatch):
    monkeypatch.setattr(planner, "ask_model", lambda q: '{"sources": ["rag"]}')
    monkeypatch.setattr(nodes.rag, "retrieve", lambda q: [{"text": "22%"}])
    monkeypatch.setattr(nodes.rag, "generate_answer", lambda q, c, **_: "La tarifa es del 22%.")


def ask(client, headers, question="¿Qué tarifa tiene el headhunting?"):
    return client.post("/agent/query", json={"question": question}, headers=headers)


def test_responde_y_el_trace_se_puede_consultar(client, auth_headers):
    response = ask(client, auth_headers)
    assert response.status_code == 200
    assert set(response.json()) == {"run_id", "answer"}

    trace = client.get(f"/agent/runs/{response.json()['run_id']}", headers=auth_headers).json()
    assert [s["node"] for s in trace["steps"]] == ["receive_question", "choose_sources", "recall_memory", "retrieve", "generate"]


def test_pregunta_vacia_la_resuelve_el_grafo(client, auth_headers):
    response = ask(client, auth_headers, "  ")
    assert response.status_code == 200
    assert "No he recibido ninguna pregunta" in response.json()["answer"]


def test_exige_token(client):
    assert ask(client, {}).status_code == 401


def test_un_fallo_es_503_sin_detalles_internos(client, auth_headers, monkeypatch):
    def broken(_question):
        raise ConnectionError("qdrant://localhost:6333 refused")

    monkeypatch.setattr(nodes.rag, "retrieve", broken)
    response = ask(client, auth_headers)
    assert response.status_code == 503
    assert "qdrant" not in response.text.lower()


def test_el_trace_de_otra_persona_es_404(client, auth_headers, register_user):
    run_id = ask(client, auth_headers).json()["run_id"]
    register_user("otra@example.com")
    login = client.post("/auth/login", data={"username": "otra@example.com", "password": "Password123"})
    other = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get(f"/agent/runs/{run_id}", headers=other).status_code == 404


def test_consulta_un_ticket_real_del_gestor(client, auth_headers, seed_report, mcp_server):
    """De extremo a extremo: endpoint → grafo → servidor MCP → API de incidencias → TinyDB."""
    created = client.post("/api/incidents", headers=auth_headers, json={
        "title": "VPN caída", "description": "Sin acceso", "category": "technical_failure",
        "origin": "internal", "branch": "miami_office",
    }).json()
    answer = ask(client, auth_headers, f"¿Cómo va la incidencia {created['id']}?").json()["answer"]
    assert "abierto" in answer and "Miami Office" in answer

    client.patch(f"/api/incidents/{created['id']}/status", json={"status": "in_progress"}, headers=auth_headers)
    answer = ask(client, auth_headers, f"¿Cómo va la incidencia {created['id']}?").json()["answer"]
    assert "en curso" in answer  # dato en vivo, no una copia indexada

    assert "resuelto" in ask(client, auth_headers, "estado del ticket 82").json()["answer"]
