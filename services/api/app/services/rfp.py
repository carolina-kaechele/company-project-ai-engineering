"""Alta y consulta de tickets de RFP. Cada alta publica `rfp_ticket_created`."""
from threading import Lock

from sqlmodel import Session, select

from app.rfp_models import Rfp, RfpTicket, RfpTicketCreate, RfpTicketEvent
from app.services.pubsub import pubsub

CHANNEL = "rfp.tickets"
# Lo que se reenvía como mucho a quien se reconecta
REPLAY_LIMIT = 100

# Guardar y publicar de uno en uno: los eventos salen en el orden de sus ids. Si no, quien
# se reconecta con Last-Event-ID podría saltarse un ticket confirmado después de otro mayor
_create_lock = Lock()


def _to_event(ticket: RfpTicket, rfp: Rfp) -> RfpTicketEvent:
    return RfpTicketEvent(
        ticket_id=f"tkt_{ticket.id:04d}",
        rfp_id=f"rfp_{rfp.id:04d}",
        client_name=rfp.client_name,
        client_hq=rfp.client_hq,
        services_requested=rfp.services_requested,
        status=ticket.status,
        created_at=ticket.created_at,
    )


def create_ticket(session: Session, data: RfpTicketCreate) -> RfpTicketEvent:
    with _create_lock:
        rfp = Rfp(
            **data.model_dump(mode="json", exclude={"deadline"}),
            deadline=data.deadline,
            departments_needed=[d.value for d in data.services_requested],
        )
        session.add(rfp)
        session.flush()
        ticket = RfpTicket(rfp_id=rfp.id)
        session.add(ticket)
        session.commit()
        event = _to_event(ticket, rfp)
        # Después del commit: nunca se avisa de un ticket que no se ha guardado
        pubsub.publish(CHANNEL, (ticket.id, event))
    return event


def list_tickets(session: Session, limit: int = 20) -> list[RfpTicketEvent]:
    query = select(RfpTicket, Rfp).join(Rfp).order_by(RfpTicket.id.desc()).limit(limit)
    return [_to_event(ticket, rfp) for ticket, rfp in session.exec(query)]


def tickets_after(session: Session, last_id: int) -> list[tuple[int, RfpTicketEvent]]:
    """Los registrados después de `last_id`, del más antiguo al más reciente."""
    query = (
        select(RfpTicket, Rfp).join(Rfp).where(RfpTicket.id > last_id)
        .order_by(RfpTicket.id.desc()).limit(REPLAY_LIMIT)
    )
    return [(ticket.id, _to_event(ticket, rfp)) for ticket, rfp in reversed(session.exec(query).all())]


def last_ticket_id(session: Session) -> int:
    return session.exec(select(RfpTicket.id).order_by(RfpTicket.id.desc()).limit(1)).first() or 0
