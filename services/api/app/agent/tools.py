"""Tools del agente: tickets e inventario, a través del servidor MCP (mcps/company-tools).

El agente es un cliente MCP más y no tiene otro camino: aquí no se importa ningún servicio de
incidencias ni de inventario. Su token lleva a la persona que pregunta y solo scopes de
lectura, así que ve lo mismo que ella y no puede cambiar nada.

Cada tool tiene contrato tipado, un timeout numérico y un `status` que el grafo usa para
elegir ruta: "ok" → responder con los datos; cualquier otro → fallback honesto.
"""
import asyncio
import json
import logging
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Literal, TypeVar

from langchain_core.tools import ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import settings
from app.inventory_catalog import AssetCategory, Office
from incidents_core.incident_model import Branch, Category, Origin, Status

logger = logging.getLogger(__name__)

TOOL_TIMEOUT_SECONDS = 4.0
MAX_ROWS = 5

R = TypeVar("R", bound=BaseModel)
# Da el token MCP de quien pregunta. Una función, para que el token no acabe en un checkpoint
McpToken = Callable[[], str]
ToolStatus = Literal["ok", "not_found", "forbidden", "timeout", "error"]

# Hilos propios: cada consulta abre su bucle asyncio y no ocupa los que atienden peticiones
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-mcp")


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketQuery(_Contract):
    """Un ticket por id (uuid del gestor o NXV-000123 del CSV) o un listado con filtros."""
    ticket_id: str | None = None
    status: Status | None = None
    category: Category | None = None
    origin: Origin | None = None
    branch: Branch | None = None


class TicketInfo(_Contract):
    """Sin título ni descripción: es texto libre de clientes y no hace falta para el estado."""
    ticket_id: str
    status: Status
    category: Category
    origin: Origin
    branch: Branch
    created_at: datetime
    updated_at: datetime


class TicketResult(_Contract):
    status: ToolStatus
    total: int = 0
    tickets: list[TicketInfo] = Field(default_factory=list)


class InventoryQuery(_Contract):
    """`product`: palabras del nombre o el SKU. Vacío = todos los de los filtros."""
    product: str = ""
    category: AssetCategory | None = None
    office: Office | None = None


class StockInfo(_Contract):
    name: str
    sku: str
    office: Office
    current_stock: int


class InventoryResult(_Contract):
    status: ToolStatus
    total: int = 0
    products: list[StockInfo] = Field(default_factory=list)


def plain(text: str) -> str:
    """Minúsculas y sin tildes."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


class McpToolError(Exception):
    """El servidor MCP ha rechazado la llamada. `code` es uno de los de su README."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def _call(name: str, arguments: dict, token: str) -> dict:
    client = MultiServerMCPClient({"nexova": {
        "transport": "http", "url": settings.MCP_URL,
        "headers": {"Authorization": f"Bearer {token}"},
        "timeout": timedelta(seconds=TOOL_TIMEOUT_SECONDS),
    }}, handle_tool_errors=False)
    async with client.session("nexova") as session:
        tools = {tool.name: tool for tool in await load_mcp_tools(session, handle_tool_errors=False)}
        call = {"type": "tool_call", "id": name, "name": name, "args": arguments}
        refused = None
        try:
            message = await tools[name].ainvoke(call)
        except ToolException as error:
            refused = json.loads(str(error))["code"]
    if refused:  # fuera de la sesión: dentro saldría envuelto en un ExceptionGroup
        raise McpToolError(refused)
    return message.artifact["structured_content"]


def call_mcp(name: str, arguments: dict, token: str) -> dict:
    """Una llamada completa: conectar, descubrir las tools, invocar y cerrar. Con timeout."""
    async def bounded() -> dict:
        async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
            return await _call(name, arguments, token)

    return _executor.submit(asyncio.run, bounded()).result()


def _run(
    name: str, arguments: dict, token: McpToken, result: type[R], rows: str, row: type[BaseModel]
) -> R:
    """Nunca lanza: el fallo viaja en `status`."""
    try:
        data = call_mcp(name, {**arguments, "limit": MAX_ROWS}, token())
        # Solo los campos que usa el agente: el servidor puede añadir otros
        found = [row(**{field: item[field] for field in row.model_fields}) for item in data[rows]]
        return result(status="ok" if found else "not_found", total=data["total"], **{rows: found})
    except McpToolError as error:
        if error.code == "not_found":
            return result(status="not_found")
        if error.code == "forbidden":
            return result(status="forbidden")
        logger.warning("Tool %s: el servidor MCP responde %s", name, error.code)
    except (ValidationError, KeyError, TypeError):
        from app.agent import harness  # usa plain() de este módulo

        logger.warning("Tool %s: la respuesta no tiene la forma esperada", name)
        harness.record("invalid_tool_result", harness.Failure.STRUCTURAL)
    except TimeoutError:
        logger.warning("Tool %s: sin respuesta a tiempo", name)
        return result(status="timeout")
    except Exception:
        logger.exception("Tool %s: fallo del servidor MCP", name)
    return result(status="error")


def lookup_tickets(query: TicketQuery, token: McpToken) -> TicketResult:
    """`tickets_search` del servidor MCP, por id o con filtros."""
    result = _run("tickets_search", query.model_dump(exclude_none=True), token, TicketResult, "tickets", TicketInfo)
    # Un ticket que no existe es un fallo; un listado con 0 resultados, una respuesta
    if result.status == "not_found" and query.ticket_id is None:
        return TicketResult(status="ok")
    return result


def lookup_inventory(query: InventoryQuery, token: McpToken) -> InventoryResult:
    """`inventory_query` del servidor MCP."""
    arguments = query.model_dump(exclude_none=True)
    return _run("inventory_query", arguments, token, InventoryResult, "products", StockInfo)
