"""Tools y planificador: contrato, timeout, solo lectura y elección de fuentes."""
import asyncio
import time

import pytest
from pydantic import ValidationError

from app.agent import planner, tools
from app.agent.runner import AGENT_SCOPES
from app.agent.tools import TicketQuery, lookup_tickets


@pytest.fixture
def no_model(monkeypatch):
    def fail(_question):
        raise ConnectionError

    monkeypatch.setattr(planner, "ask_model", fail)


@pytest.mark.parametrize(("question", "sources"), [
    ("¿En qué estado está el ticket 482?", ["incidents"]),
    ("Estado de NXV-000007", ["incidents"]),
    ("¿Cuántas incidencias abiertas hay en Miami?", ["incidents"]),
    ("¿Nos quedan ratones en Valencia?", ["inventory"]),
    ("¿Qué pasa si la terna no me convence?", ["rag"]),
    ("¿Cuánto cuesta un programa de 8 semanas?", ["rag"]),
    ("¿Cómo va el ticket 12 y qué descuento puedo ofrecer?", ["incidents", "rag"]),
])
def test_las_reglas_eligen_la_fuente(no_model, question, sources):
    plan, decided_by = planner.make_plan(question)
    assert (plan.sources, decided_by) == (sources, "rules")


def test_el_modelo_decide_y_sus_filtros_se_validan(monkeypatch):
    monkeypatch.setattr(planner, "ask_model", lambda q: (
        '```json\n{"sources": ["rag", "incidents"], "ticket_query": {"status": "open"}}\n```'
    ))
    plan, decided_by = planner.make_plan("¿Qué avisos siguen sin resolver?")
    assert decided_by == "model"
    assert plan.sources == ["incidents", "rag"]
    assert plan.ticket_query.status == "open"


@pytest.mark.parametrize("output", [
    "no es json", '{"sources": ["delete_ticket"]}', '{"sources": []}',
    '{"sources": ["incidents"], "ticket_query": {"status": "borrado"}}',
])
def test_un_plan_no_valido_del_modelo_se_descarta(monkeypatch, output):
    monkeypatch.setattr(planner, "ask_model", lambda q: output)
    plan, decided_by = planner.make_plan("¿Qué servicios ofrecemos?")
    assert (plan.sources, decided_by) == (["rag"], "rules")


def test_el_modelo_no_puede_inventar_un_ticket(monkeypatch):
    monkeypatch.setattr(planner, "ask_model", lambda q: (
        '{"sources": ["incidents"], "ticket_query": {"ticket_id": "NXV-000001"}}'
    ))
    plan, _ = planner.make_plan("¿Cómo va lo de ayer?")
    assert plan.ticket_query.ticket_id is None


def test_timeout_numerico_y_sin_colgar_el_grafo(monkeypatch):
    assert 3 <= tools.TOOL_TIMEOUT_SECONDS <= 5
    monkeypatch.setattr(tools, "TOOL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(tools, "_call", lambda *_: asyncio.sleep(0.5))
    start = time.perf_counter()
    assert lookup_tickets(TicketQuery(), token=lambda: "token").status == "timeout"
    assert time.perf_counter() - start < 0.4


def test_el_contrato_rechaza_filtros_desconocidos():
    with pytest.raises(ValidationError):
        TicketQuery(status="borrado")


@pytest.mark.parametrize(("code", "status"), [
    ("not_found", "not_found"), ("forbidden", "forbidden"), ("insufficient_scope", "error"),
    ("upstream_unavailable", "error"),
])
def test_los_codigos_del_servidor_mcp_eligen_la_ruta(monkeypatch, code, status):
    async def refuse(*_):
        raise tools.McpToolError(code)

    monkeypatch.setattr(tools, "_call", refuse)
    query = TicketQuery(ticket_id="NXV-000001")
    assert lookup_tickets(query, token=lambda: "token").status == status


def test_el_agente_solo_pide_scopes_de_lectura():
    assert AGENT_SCOPES and all(scope.endswith(":read") for scope in AGENT_SCOPES)
