"""Router de tickets de RFP y su stream de notificaciones (SSE)."""
import asyncio
import time
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from app import database
from app.access_catalog import RFP_DEPARTMENT, Capability
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.deps import oauth2_scheme, token_expiry
from app.permissions import require_in
from app.rfp_models import RfpTicketCreate, RfpTicketEvent
from app.services import rfp
from app.services.pubsub import SubscriberTooSlow, pubsub

# Las RFP son de Ventas. Leer y registrar solo pide rol de empleado
router = APIRouter(
    prefix="/rfp", tags=["rfp"], dependencies=[Depends(require_in(RFP_DEPARTMENT, Capability.CREATE))]
)

EVENT_NAME = "rfp_ticket_created"
# Un comentario cada 15 s: los proxies suelen cortar las conexiones inactivas a los 30-60 s
KEEPALIVE_SECONDS = 15.0


@router.post("/tickets", response_model=RfpTicketEvent, status_code=201)
def create_ticket(
    data: RfpTicketCreate,
    session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> RfpTicketEvent:
    """Registra una RFP válida: nace en `analyzing` y se notifica a los dashboards abiertos."""
    ticket = rfp.create_ticket(session, data)
    auditor.record("rfp_ticket.created", "rfp_ticket", ticket.ticket_id, department_id=RFP_DEPARTMENT)
    return ticket


@router.get("/tickets", response_model=list[RfpTicketEvent])
def list_tickets(
    limit: Annotated[int, Query(ge=1, le=100)] = 20, session: Session = Depends(get_db)
) -> list[RfpTicketEvent]:
    """Los más recientes primero."""
    return rfp.list_tickets(session, limit)


def sse_frame(event_id: int, event: RfpTicketEvent) -> str:
    return f"id: {event_id}\nevent: {EVENT_NAME}\ndata: {event.model_dump_json()}\n\n"


def _missed(last_event_id: int | None) -> tuple[int, list[tuple[int, RfpTicketEvent]]]:
    with Session(database.engine) as session:
        if last_event_id is None:
            return rfp.last_ticket_id(session), []
        return last_event_id, rfp.tickets_after(session, last_event_id)


async def ticket_stream(
    request: Request, last_event_id: int | None, expires_at: float
) -> AsyncIterator[str]:
    # Suscribirse ANTES de leer la BD: un ticket registrado entre medias llega por la cola
    # y, si también estaba en la lectura, se descarta por su id
    with pubsub.subscribe(rfp.CHANNEL) as subscription:
        sent, missed = await run_in_threadpool(_missed, last_event_id)
        # Primer frame: el cliente ya tiene un id desde el que recuperar, aunque no haya tickets
        yield f"id: {sent}\n: conectado\n\n"
        for event_id, event in missed:
            sent = event_id
            yield sse_frame(event_id, event)

        # El stream no vive más que el token que lo abrió: el cliente se reconecta con el suyo
        while (remaining := expires_at - time.time()) > 0 and not await request.is_disconnected():
            try:
                event_id, event = await asyncio.wait_for(
                    subscription.get(), timeout=min(KEEPALIVE_SECONDS, remaining)
                )
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            except SubscriberTooSlow:
                return  # se reconecta y recupera lo pendiente con Last-Event-ID
            if event_id > sent:
                sent = event_id
                yield sse_frame(event_id, event)


@router.get("/events")
async def events(
    request: Request,
    token: str = Depends(oauth2_scheme),
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
) -> StreamingResponse:
    """SSE con `rfp_ticket_created`. Mismo JWT que el resto de la API, en Authorization.

    Con la cabecera Last-Event-ID reenvía antes los tickets registrados desde ese id.
    """
    return StreamingResponse(
        ticket_stream(request, last_event_id, token_expiry(token)),
        media_type="text/event-stream",
        # X-Accel-Buffering: sin esto, nginx retiene los eventos
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
