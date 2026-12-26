"""Router de RFP: subir el PDF, consultar el ticket y el stream de avisos (SSE).

Los agentes están en data/pipelines/rfp_intake: aquí solo se lanzan y se consulta el resultado."""
import asyncio
import time
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from app import database
from app.access_catalog import RFP_DEPARTMENT, Capability
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.deps import oauth2_scheme, token_expiry
from app.permissions import require_in
from app.rfp_models import (
    Department,
    FinalDocumentRead,
    NodeRunRead,
    ReopenCreate,
    RfpTicketCreate,
    RfpTicketEvent,
    TicketDetail,
    TicketSummary,
)
from app.services import rfp
from app.services.pubsub import SubscriberTooSlow, pubsub

# Las RFP son de Ventas. Leer y registrar solo pide rol de empleado
router = APIRouter(
    prefix="/rfp", tags=["rfp"], dependencies=[Depends(require_in(RFP_DEPARTMENT, Capability.CREATE))]
)

EVENT_NAME = "rfp_ticket_created"
# Un comentario cada 15 s: los proxies suelen cortar las conexiones inactivas a los 30-60 s
KEEPALIVE_SECONDS = 15.0


MAX_PDF = 10 * 1024 * 1024
NOT_FOUND = "Esa solicitud no existe"


@router.post("/uploads", response_model=TicketSummary, status_code=202)
def upload_rfp(file: UploadFile = File(...), auditor: Auditor = Depends(get_auditor)) -> TicketSummary:
    """Recibe la RFP en PDF. Responde al momento con el ticket en `analizando`; el análisis sigue
    en segundo plano y se consulta en GET /rfp/tickets/{ticket_id}."""
    if (file.size or 0) > MAX_PDF:
        raise HTTPException(status_code=413, detail="El PDF supera el tamaño máximo de 10 MB.")
    content = file.file.read()
    # Por su contenido, no por el nombre ni por lo que diga el navegador
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="El fichero tiene que ser un PDF.")
    ticket = rfp.upload(content, file.filename or "rfp.pdf")
    auditor.record("rfp_ticket.created", "rfp_ticket", ticket.ticket_id, department_id=RFP_DEPARTMENT)
    return ticket


@router.post("/tickets", response_model=RfpTicketEvent, status_code=201)
def create_ticket(
    data: RfpTicketCreate,
    session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> RfpTicketEvent:
    """Registra a mano una RFP sin PDF: se avisa a los dashboards abiertos y no se analiza."""
    ticket = rfp.create_ticket(session, data)
    auditor.record("rfp_ticket.created", "rfp_ticket", ticket.ticket_id, department_id=RFP_DEPARTMENT)
    return ticket


@router.get("/tickets", response_model=list[TicketSummary])
def list_tickets(
    limit: Annotated[int, Query(ge=1, le=100)] = 20, session: Session = Depends(get_db)
) -> list[TicketSummary]:
    """Los más recientes primero."""
    return rfp.list_tickets(session, limit)


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
def read_ticket(ticket_id: str, session: Session = Depends(get_db)) -> TicketDetail:
    """Lo que Ventas necesita saber sin abrir el PDF: qué pide el cliente y qué pedir a quién."""
    found = rfp.read_ticket(session, ticket_id)
    if found is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return found


@router.get("/tickets/{ticket_id}/runs", response_model=list[NodeRunRead])
def read_runs(ticket_id: str, session: Session = Depends(get_db)) -> list[NodeRunRead]:
    """Qué agente hizo qué, con qué entrada y salida, y en qué orden."""
    return rfp.list_runs(session, ticket_id)


@router.post("/tickets/{ticket_id}/retry", status_code=202)
def retry_ticket(ticket_id: str, auditor: Auditor = Depends(get_auditor)) -> dict:
    """Vuelve a analizar una RFP cuyo análisis falló."""
    if not rfp.retry(ticket_id):
        raise HTTPException(status_code=409, detail="Esta solicitud no tiene un análisis fallido")
    auditor.record("rfp_ticket.retried", "rfp_ticket", ticket_id, department_id=RFP_DEPARTMENT)
    return {"ticket_id": ticket_id}


@router.get("/tickets/{ticket_id}/document", response_model=FinalDocumentRead)
def read_document(ticket_id: str, session: Session = Depends(get_db)) -> FinalDocumentRead:
    """La propuesta final. Solo existe cuando han firmado todos los departamentos."""
    found = rfp.read_document(session, ticket_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Esa solicitud todavía no tiene documento final")
    return found


@router.post(
    "/tickets/{ticket_id}/sections/{department_id}/reopen", status_code=202,
    dependencies=[Depends(require_in(RFP_DEPARTMENT, Capability.UPDATE))],
)
def reopen_section(
    ticket_id: str, department_id: Department, body: ReopenCreate, auditor: Auditor = Depends(get_auditor)
) -> dict:
    """Vuelve a pedir la aprobación de una sección rechazada. Supervisor de Ventas."""
    if not rfp.reopen(ticket_id, department_id, body.comment):
        raise HTTPException(status_code=409, detail="Esa sección no está rechazada")
    auditor.record(
        "rfp_section.reopened", "rfp_ticket", ticket_id, department_id=RFP_DEPARTMENT, section=department_id.value
    )
    return {"ticket_id": ticket_id}


def sse_frame(event_id: int, event: RfpTicketEvent) -> str:
    return f"id: {event_id}\nevent: {EVENT_NAME}\ndata: {event.model_dump_json()}\n\n"


def _missed(last_event_id: int | None) -> tuple[int, list[tuple[int, RfpTicketEvent]]]:
    with Session(database.engine) as session:
        if last_event_id is None:
            return rfp.last_event_id(session), []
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
