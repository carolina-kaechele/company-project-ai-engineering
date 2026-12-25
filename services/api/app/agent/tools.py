"""Tools de solo lectura del agente: una consulta tickets y otra, inventario.

Leen los servicios reales en proceso (app.services.incidents y app.services.inventory),
porque viven en la misma API: no hay salto HTTP ni token de servicio que pasar. La
autenticación la exige el endpoint del agente. De esos servicios solo se importan
funciones de lectura.

Cada tool tiene contrato tipado, un timeout numérico y un `status` que el grafo usa para
elegir ruta: "ok" → responder con los datos; cualquier otro → fallback honesto.
"""
import logging
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import datetime
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from app import database
from app.access_catalog import ASSET_DEPARTMENTS
from app.inventory_catalog import AssetCategory, Office
from app.services.incidents import (
    department_of,
    get_valid_incident,
    list_incidents,
    resolve_ticket_id,
)
from app.services.inventory import list_assets
from incidents_core.incident_model import Branch, Category, Origin, Status

logger = logging.getLogger(__name__)

TOOL_TIMEOUT_SECONDS = 4.0
MAX_ROWS = 5

R = TypeVar("R", bound=BaseModel)
# Dice si quien pregunta puede ver los datos de un departamento (Access.sees)
Sees = Callable[[str], bool]
ToolStatus = Literal["ok", "not_found", "forbidden", "timeout", "error"]

# Hilos propios: una consulta colgada no ocupa los que atienden peticiones
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-tool")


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


def _run(
    name: str, call: Callable[[], R], result: type[R], timeout: float | None = None
) -> R:
    """Ejecuta la consulta con timeout. Nunca lanza: el fallo viaja en `status`."""
    future = _executor.submit(call)
    try:
        return future.result(timeout=TOOL_TIMEOUT_SECONDS if timeout is None else timeout)
    except FutureTimeoutError:
        future.cancel()
        logger.warning("Tool %s: sin respuesta a tiempo", name)
        return result(status="timeout")
    except Exception:
        logger.exception("Tool %s: fallo del servicio", name)
        return result(status="error")


def plain(text: str) -> str:
    """Minúsculas y sin tildes."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def lookup_tickets(query: TicketQuery, sees: Sees) -> TicketResult:
    """GET /api/incidents o GET /api/incidents/{id}, a través de su capa de servicio.

    La tool no pasa por los routers, así que aplica aquí el alcance de quien pregunta: el
    agente no puede enseñar lo que esa persona no vería por su cuenta."""

    def call() -> TicketResult:
        if query.ticket_id:
            incident = get_valid_incident(resolve_ticket_id(query.ticket_id))
            if incident and not sees(department_of(incident)):
                return TicketResult(status="forbidden")
            found = [incident] if incident else []
        else:
            found = list_incidents(**query.model_dump(exclude={"ticket_id"}), visible=sees)
        fields = set(TicketInfo.model_fields) - {"ticket_id"}
        tickets = [
            # El id con el que se preguntó, para que la respuesta se reconozca
            TicketInfo(ticket_id=query.ticket_id or doc["id"], **{f: doc[f] for f in fields})
            for doc in found[:MAX_ROWS]
        ]
        # Un ticket que no existe es un fallo; un listado con 0 resultados, una respuesta
        missing = query.ticket_id is not None and not tickets
        return TicketResult(status="not_found" if missing else "ok", total=len(found), tickets=tickets)

    return _run("lookup_tickets", call, TicketResult)


def lookup_inventory(query: InventoryQuery, sees: Sees) -> InventoryResult:
    """GET /inventory/products, a través de su capa de servicio."""

    def call() -> InventoryResult:
        with Session(database.engine) as session:
            assets = list_assets(session, office=query.office, category=query.category)
        assets = [a for a in assets if sees(ASSET_DEPARTMENTS[a.category])]
        if stems := [plain(word)[:5] for word in query.product.split() if len(word) > 2]:
            # Por raíz y sin tildes: "portátiles" encuentra "Portátil"
            assets = [
                a for a in assets
                if any(w.startswith(s) for s in stems for w in plain(f"{a.name} {a.sku}").split())
                or plain(a.sku) in plain(query.product)
            ]
        products = [
            StockInfo(**asset.model_dump(include=set(StockInfo.model_fields)))
            for asset in assets[:MAX_ROWS]
        ]
        return InventoryResult(
            status="ok" if products else "not_found", total=len(assets), products=products
        )

    return _run("lookup_inventory", call, InventoryResult)
