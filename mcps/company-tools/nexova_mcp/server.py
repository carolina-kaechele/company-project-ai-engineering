"""Servidor MCP de Nexova. Transporte Streamable HTTP, sin estado: ver README."""
import json
import logging
import time
import unicodedata
from datetime import datetime
from typing import Annotated, Literal

import uvicorn
from fastmcp import FastMCP
from fastmcp.exceptions import ValidationError as ArgumentsError
from fastmcp.server.middleware import Middleware
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware as HttpMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Mount

from incidents_core.incident_model import Branch, Category, Origin, Status
from nexova_mcp import api
from nexova_mcp.auth import bearer_auth, mcp_auth, require_scope
from nexova_mcp.config import settings
from nexova_mcp.errors import CODES, CodedError

logger = logging.getLogger("nexova.mcp")

INSTRUCTIONS = f"""\
Herramientas internas de Nexova Solutions: tickets del gestor de incidencias e inventario de oficina.

Puedes crear tickets, consultarlos y cambiar su estado. El inventario solo se puede consultar.
No puedes borrar nada, ni ver el título o la descripción de un ticket: llevan datos de clientes.

Actúas en nombre de una persona, con su rol y su departamento. Un ticket nuevo es de su departamento.

Los errores llegan con isError y un JSON con "code" y "message". Códigos:
{chr(10).join(f"- {code}: {meaning}" for code, meaning in CODES.items())}
"""


class CallLog(Middleware):
    """Una línea por llamada: cliente, persona, tool y resultado. Nunca los argumentos: el texto
    de un ticket puede llevar datos personales."""

    async def on_call_tool(self, context, call_next):
        start = time.perf_counter()
        result = "error"
        try:
            response = await call_next(context)
            result = "ok"
            return response
        except CodedError as error:
            result = error.code
            raise
        except (ValidationError, ArgumentsError) as error:
            result = "validation_error"
            fields = {
                ".".join(map(str, e["loc"])) for e in getattr(error, "errors", lambda: [])()
            }
            raise CodedError(result, f"Revisa: {', '.join(sorted(fields))}" if fields else None) from None
        finally:
            info = mcp_auth.auth_info
            logger.info(json.dumps({
                "client": info.client_id if info else None, "user": info.subject if info else None,
                "tool": context.message.name, "result": result,
                "ms": round((time.perf_counter() - start) * 1000),
            }))


mcp = FastMCP("nexova-company-tools", instructions=INSTRUCTIONS, middleware=[CallLog()], mask_error_details=True)

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)


# --- Tickets ---------------------------------------------------------------------------


class Ticket(BaseModel):
    ticket_id: str
    status: Status
    category: Category
    origin: Origin
    branch: Branch
    created_at: datetime
    updated_at: datetime


class TicketList(BaseModel):
    total: int = Field(description="Cuántos hay en total, aunque se devuelvan menos")
    tickets: list[Ticket]


TicketId = Annotated[str, Field(
    description="Id del ticket (uuid) o su número histórico (NXV-000482)", pattern=r"^[A-Za-z0-9-]{1,40}$"
)]
Limit = Annotated[int, Field(description="Máximo de filas", ge=1, le=50)]


def _ticket(incident: dict, ticket_id: str | None = None) -> Ticket:
    return Ticket(ticket_id=ticket_id or incident["id"], **{k: incident[k] for k in Ticket.model_fields if k in incident})


@mcp.tool(annotations=READ)
async def tickets_search(
    ticket_id: TicketId | None = None,
    status: Status | None = None,
    category: Category | None = None,
    origin: Origin | None = None,
    branch: Branch | None = None,
    limit: Limit = 20,
) -> TicketList:
    """Consulta el estado de un ticket (con ticket_id) o lista los que cumplan los filtros, los
    más recientes primero. Con ticket_id se ignoran los demás filtros.

    Scope: tickets:read. Errores: not_found, forbidden."""
    if ticket_id:
        incident = (await api.request("tickets:read", "GET", f"/api/incidents/{ticket_id}")).json()
        return TicketList(total=1, tickets=[_ticket(incident, ticket_id)])
    filters = {"status": status, "category": category, "origin": origin, "branch": branch}
    found = (await api.request(
        "tickets:read", "GET", "/api/incidents", params={k: v for k, v in filters.items() if v}
    )).json()
    return TicketList(total=len(found), tickets=[_ticket(incident) for incident in found[:limit]])


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False))
async def tickets_create(
    title: Annotated[str, Field(description="Resumen en una línea", min_length=1, max_length=200)],
    description: Annotated[str, Field(description="Qué ha pasado", min_length=1, max_length=5000)],
    category: Category,
    origin: Annotated[Origin, Field(description="Quién lo comunica: cliente, una sede o alguien interno")],
    branch: Annotated[Branch, Field(description="Sede afectada")],
) -> Ticket:
    """Crea un ticket. Empieza en "open" y es del departamento de la persona del token. Repetir la
    llamada crea otro ticket.

    Scope: tickets:write. Errores: validation_error, forbidden."""
    body = {"title": title, "description": description, "category": category, "origin": origin, "branch": branch}
    return _ticket((await api.request("tickets:write", "POST", "/api/incidents", json=body)).json())


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False))
async def tickets_update_status(
    ticket_id: TicketId,
    status: Annotated[Status, Field(description="Estado nuevo")],
    confirmed: Annotated[bool, Field(
        description="true solo si una persona ha confirmado el cierre. No lo pongas por tu cuenta"
    )] = False,
) -> Ticket:
    """Cambia el estado de un ticket. "resolved" y "discarded" son finales: no se pueden deshacer.
    Cerrar quejas o tickets sobre personas necesita confirmed=true.

    Scope: tickets:write. Errores: not_found, invalid_transition, confirmation_required,
    forbidden."""
    incident = (await api.request(
        "tickets:write", "PATCH", f"/api/incidents/{ticket_id}/status",
        json={"status": status, "confirmed": confirmed},
    )).json()
    return _ticket(incident, ticket_id)


# --- Inventario ----------------------------------------------------------------------------


class Product(BaseModel):
    name: str
    sku: str
    category: str
    office: str
    current_stock: int


class ProductList(BaseModel):
    total: int = Field(description="Cuántos hay en total, aunque se devuelvan menos")
    products: list[Product]


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _matches(product: dict, search: str) -> bool:
    """Por raíz y sin tildes: "portátiles" encuentra "Portátil". O el SKU exacto."""
    stems = [_plain(word)[:5] for word in search.split() if len(word) > 2]
    words = _plain(f"{product['name']} {product['sku']}").split()
    return (
        not stems
        or any(word.startswith(stem) for stem in stems for word in words)
        or _plain(product["sku"]) in _plain(search)
    )


@mcp.tool(annotations=READ)
async def inventory_query(
    product: Annotated[str, Field(description="Palabras del nombre o el SKU. Vacío: todos", max_length=200)] = "",
    category: Literal["hardware", "peripherals", "office_supplies", "training_materials"] | None = None,
    office: Literal["Valencia", "Miami"] | None = None,
    limit: Limit = 20,
    operation: Annotated[str, Field(
        description='Solo "read". Cualquier otra ("create", "update", "delete"...) se rechaza con '
        "inventory_read_only: las entradas y salidas de stock se registran en el backoffice"
    )] = "read",
) -> ProductList:
    """Consulta las existencias de los activos de oficina que ve la persona del token. SOLO LECTURA:
    este servidor no puede cambiar el inventario.

    Scope: inventory:read. Errores: inventory_read_only."""
    require_scope("inventory:read")
    if operation != "read":
        raise CodedError(
            "inventory_read_only",
            "El inventario es de solo lectura desde aquí. Las entradas y salidas se registran en el backoffice.",
        )
    params = {k: v for k, v in {"category": category, "office": office}.items() if v}
    found = (await api.request("inventory:read", "GET", "/inventory/products", params=params)).json()
    found = [row for row in found if _matches(row, product)]
    return ProductList(
        total=len(found), products=[Product(**{k: row[k] for k in Product.model_fields}) for row in found[:limit]]
    )


# --- HTTP --------------------------------------------------------------------------------------

# Sin estado: cada petición trae su token y no hereda la sesión de otra
mcp_app = mcp.http_app(
    path="/mcp", stateless_http=True, json_response=True, middleware=[HttpMiddleware(bearer_auth)]
)
app = Starlette(
    routes=[*mcp_auth.resource_metadata_router().routes, Mount("/", mcp_app)],
    lifespan=mcp_app.lifespan,
    # Clientes MCP que corren en un navegador. Sin cookies: solo sirve quien trae un token
    middleware=[HttpMiddleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"],
        expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
    )],
)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(app, host="127.0.0.1", port=settings.PORT, log_level="warning")


if __name__ == "__main__":
    main()
