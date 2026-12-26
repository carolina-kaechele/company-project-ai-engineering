"""Tickets de RFP: alta, consulta y arranque del flujo (data/pipelines/rfp_intake).

La API no tiene lógica de agentes: guarda el PDF, lanza el grafo en segundo plano y consulta.
"""
import logging
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

from sqlmodel import Session, col, func, select

from app import database
from app.agent.guardrails import find_injection
from app.rfp_models import (
    EVENT_STATUS,
    DepartmentSection,
    NodeRunRead,
    Rfp,
    RfpNodeRun,
    RfpTicket,
    RfpTicketCreate,
    RfpTicketEvent,
    SectionRead,
    TicketDetail,
    TicketSummary,
)
from app.services.pubsub import pubsub
from data.pipelines.rfp_intake.document import DocumentError
from data.pipelines.rfp_intake.drafting import get_drafting_graph
from data.pipelines.rfp_intake.intake import get_intake_graph
from data.pipelines.rfp_intake.llm import AgentError
from data.pipelines.rfp_intake.runtime import Runtime
from data.pipelines.rfp_intake.schemas import (
    DEPARTMENTS,
    DepartmentId,
    Draft,
    EvaluationResult,
    Handoff,
    Metadata,
    Section,
    SectionStatus,
    Status,
)

logger = logging.getLogger(__name__)

CHANNEL = "rfp.tickets"
# Lo que se reenvía como mucho a quien se reconecta
REPLAY_LIMIT = 100
UNKNOWN_CLIENT = "Cliente sin identificar"

# data/raw/ del monorepo. Con NEXOVA_DATA_DIR (tests y e2e), dentro de esa carpeta
RAW_DIR = (
    Path(os.environ["NEXOVA_DATA_DIR"]) / "raw" if os.environ.get("NEXOVA_DATA_DIR")
    else Path(__file__).resolve().parents[4] / "data" / "raw"
)

# Numerar y publicar de uno en uno: los eventos salen en el orden de su número. Si no, quien
# se reconecta con Last-Event-ID podría saltarse un aviso confirmado después de otro mayor
_announce_lock = Lock()
# Los análisis tardan minutos y no ocupan los hilos que atienden peticiones
_jobs = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rfp")


def _number(ticket_id: str) -> int | None:
    digits = ticket_id.removeprefix("tkt_")
    return int(digits) if ticket_id.startswith("tkt_") and digits.isascii() and digits.isdigit() and len(digits) < 10 else None


# --- Aviso en tiempo real ----------------------------------------------------------------


def _to_event(ticket: RfpTicket, rfp: Rfp) -> RfpTicketEvent:
    return RfpTicketEvent(
        ticket_id=ticket.ticket_id,
        rfp_id=f"rfp_{rfp.id:04d}",
        client_name=rfp.client_name or UNKNOWN_CLIENT,
        client_hq=rfp.client_hq,
        services_requested=rfp.services_requested,
        status=EVENT_STATUS[Status(ticket.status)],
        created_at=ticket.created_at,
    )


def _announce(session: Session, ticket: RfpTicket, rfp: Rfp) -> RfpTicketEvent:
    """`rfp_ticket_created`, una vez por ticket. Hace el commit."""
    with _announce_lock:
        ticket.event_seq = last_event_id(session) + 1
        session.add(ticket)
        session.commit()
        event = _to_event(ticket, rfp)
        # Después del commit: nunca se avisa de un ticket que no se ha guardado
        pubsub.publish(CHANNEL, (ticket.event_seq, event))
    return event


def tickets_after(session: Session, last_id: int) -> list[tuple[int, RfpTicketEvent]]:
    """Los avisados después de `last_id`, del más antiguo al más reciente."""
    query = (
        select(RfpTicket, Rfp).join(Rfp).where(col(RfpTicket.event_seq) > last_id)
        .order_by(col(RfpTicket.event_seq).desc()).limit(REPLAY_LIMIT)
    )
    return [(ticket.event_seq, _to_event(ticket, rfp)) for ticket, rfp in reversed(session.exec(query).all())]


def last_event_id(session: Session) -> int:
    return session.exec(select(func.max(RfpTicket.event_seq))).one() or 0


# --- Alta -------------------------------------------------------------------------------------


def create_ticket(session: Session, data: RfpTicketCreate) -> RfpTicketEvent:
    """Una RFP registrada a mano, sin PDF: se avisa, pero no hay nada que analizar."""
    rfp = Rfp(
        **data.model_dump(mode="json", exclude={"deadline"}), deadline=data.deadline,
        departments_needed=[d.value for d in data.services_requested],
    )
    session.add(rfp)
    session.flush()
    ticket = RfpTicket(rfp_id=rfp.id)
    session.add(ticket)
    session.flush()
    return _announce(session, ticket, rfp)


def upload(content: bytes, file_name: str) -> TicketSummary:
    """Guarda el PDF, crea el ticket en `analizando` y vuelve. El análisis sigue por su cuenta."""
    with Session(database.engine) as session:
        rfp = Rfp()
        session.add(rfp)
        session.flush()
        ticket = RfpTicket(rfp_id=rfp.id, file_name=file_name[:200])
        session.add(ticket)
        session.flush()
        # El nombre en disco es el del ticket: el que manda el navegador no toca la ruta
        ticket.raw_pdf_path = f"rfp/{ticket.ticket_id}.pdf"
        path = RAW_DIR / ticket.raw_pdf_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        session.commit()
        created = _summary(session, ticket, rfp)
    _jobs.submit(run_intake, created.ticket_id)
    return created


# En estos estados hay agentes trabajando
_ANALYZING = {Status.ANALIZANDO}
_WRITING = {Status.ANALISIS_COMPLETO, Status.GENERANDO_BORRADOR, Status.EN_EVALUACION}
_FINISHED = {SectionStatus.PASSED, SectionStatus.NEEDS_HUMAN_REVIEW}


def retry(ticket_id: str) -> bool:
    """Sigue desde donde falló: el análisis o la redacción. False si no está en ese caso."""
    with Session(database.engine) as session:
        ticket = session.get(RfpTicket, _number(ticket_id) or 0)
        if ticket is None or not ticket.failed or not ticket.raw_pdf_path:
            return False
        status = Status(ticket.status)
        ticket.failed, ticket.status_reason = False, None
        session.add(ticket)
        session.commit()
    _jobs.submit(run_intake if status in _ANALYZING else run_drafting, ticket_id)
    return True


def fail_interrupted() -> None:
    """Al arrancar: lo que se quedó a medias al parar la API se marca para poder reintentarlo."""
    with Session(database.engine) as session:
        for ticket in session.exec(select(RfpTicket).where(
            col(RfpTicket.status).in_([s.value for s in _ANALYZING | _WRITING]),
            col(RfpTicket.raw_pdf_path).is_not(None), col(RfpTicket.failed).is_(False),
        )).all():
            if ticket.status in _ANALYZING or _unfinished(session, ticket.id):
                ticket.failed, ticket.status_reason = True, "El trabajo se interrumpió"
                session.add(ticket)
        session.commit()


def _unfinished(session: Session, number: int) -> list[DepartmentId]:
    """Departamentos que aún no tienen una sección terminada."""
    rows = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == number)).all()
    return [DepartmentId(row.department_id) for row in rows if row.section_status not in _FINISHED]


# --- Lo que el flujo pide a la BD (runtime.Store) --------------------------------------------------


class SqlStore:
    """Cada operación, su transacción: si el flujo falla a la mitad, lo anterior está guardado."""

    def _update(self, ticket_id: str, change) -> None:
        with Session(database.engine) as session:
            ticket = session.get_one(RfpTicket, _number(ticket_id))
            rfp = session.get_one(Rfp, ticket.rfp_id)
            change(session, ticket, rfp)
            ticket.updated_at = datetime.now(UTC)
            session.add_all([ticket, rfp])
            session.commit()

    def set_status(self, ticket_id: str, status: Status, reason: str | None = None) -> None:
        def change(_session, ticket: RfpTicket, _rfp) -> None:
            # Los departamentos van a la vez: si uno ya se está evaluando, otro que empieza no
            # devuelve el ticket a "generando_borrador"
            if status is Status.GENERANDO_BORRADOR and ticket.status == Status.EN_EVALUACION:
                return
            ticket.status, ticket.status_reason, ticket.failed = status.value, reason, False

        self._update(ticket_id, change)

    def save_document(self, ticket_id: str, readability: dict, suspicious: bool) -> None:
        def change(_session, _ticket, rfp: Rfp) -> None:
            rfp.readability, rfp.suspicious = readability, suspicious

        self._update(ticket_id, change)

    def save_metadata(self, ticket_id: str, metadata: Metadata) -> None:
        """Con el cliente identificado, se avisa a Ventas: ya se sabe que es una RFP de verdad."""
        def change(_session, _ticket, rfp: Rfp) -> None:
            for field, value in metadata.model_dump(mode="json", exclude={"deadline"}).items():
                setattr(rfp, field, value)
            rfp.deadline = metadata.deadline

        self._update(ticket_id, change)
        with Session(database.engine) as session:
            ticket = session.get_one(RfpTicket, _number(ticket_id))
            if ticket.event_seq is None:  # en un reintento ya se avisó
                _announce(session, ticket, session.get_one(Rfp, ticket.rfp_id))

    def save_section(self, ticket_id: str, section: Section) -> None:
        with Session(database.engine) as session:
            number = _number(ticket_id)
            row = session.exec(select(DepartmentSection).where(
                DepartmentSection.ticket_id == number, DepartmentSection.department_id == section.department_id.value
            )).first() or DepartmentSection(ticket_id=number, department_id=section.department_id.value, contact="")
            analysis = section.analysis.model_dump(mode="json")
            row.contact = section.contact
            row.key_aspects, row.requests = analysis["key_aspects"], analysis["requests"]
            row.open_questions = analysis["open_questions"]
            session.add(row)
            session.commit()

    def save_handoff(self, ticket_id: str, handoff: Handoff) -> None:
        def change(_session, ticket: RfpTicket, rfp: Rfp) -> None:
            ticket.handoff = handoff.model_dump(mode="json")
            rfp.departments_needed = [s.department_id.value for s in handoff.sections]

        self._update(ticket_id, change)

    def save_draft(
        self, ticket_id: str, department_id: DepartmentId, status: SectionStatus, iteration: int,
        draft: Draft, evaluation: EvaluationResult | None,
    ) -> None:
        with Session(database.engine) as session:
            row = session.exec(select(DepartmentSection).where(
                DepartmentSection.ticket_id == _number(ticket_id), DepartmentSection.department_id == department_id.value
            )).one()
            row.section_status, row.iterations = status.value, iteration
            row.draft_content = draft.model_dump(mode="json")
            row.evaluation_results = evaluation.dump() if evaluation else None
            session.add(row)
            session.commit()

    def other_clients(self, ticket_id: str) -> list[str]:
        """Clientes de otras RFP: ninguno puede aparecer en esta propuesta."""
        with Session(database.engine) as session:
            own = session.get_one(Rfp, session.get_one(RfpTicket, _number(ticket_id)).rfp_id).client_name
            names = session.exec(select(Rfp.client_name).where(col(Rfp.client_name).is_not(None)).distinct()).all()
        return [name for name in names if name != own]

    def log_node(self, ticket_id: str, run: dict[str, Any]) -> None:
        with Session(database.engine) as session:
            session.add(RfpNodeRun(ticket_id=_number(ticket_id), **run))
            session.commit()


def _runtime() -> Runtime:
    return Runtime(store=SqlStore(), find_injection=find_injection)


def _mark_failed(ticket_id: str, reason: str) -> None:
    with Session(database.engine) as session:
        ticket = session.get(RfpTicket, _number(ticket_id))
        if ticket is not None:
            ticket.failed, ticket.status_reason = True, reason
            ticket.updated_at = datetime.now(UTC)
            session.add(ticket)
            session.commit()


@contextmanager
def _guarded(ticket_id: str) -> Iterator[None]:
    """Un fallo no cambia el estado ni pierde el ticket: queda marcado para reintentar."""
    try:
        yield
    except DocumentError as error:
        _mark_failed(ticket_id, str(error))
    except AgentError as error:
        logger.warning("RFP %s: %s", ticket_id, error)
        _mark_failed(ticket_id, "El modelo no ha respondido bien. Vuelve a intentarlo.")
    except Exception:
        logger.exception("RFP %s: fallo del flujo", ticket_id)
        _mark_failed(ticket_id, "Ha fallado el proceso. Vuelve a intentarlo.")


def _config() -> dict:
    return {"configurable": {"runtime": _runtime()}}


def run_intake(ticket_id: str) -> None:
    """Parte 1. Si es una RFP, deja el handoff y arranca la Parte 2."""
    with _guarded(ticket_id):
        with Session(database.engine) as session:
            path = RAW_DIR / session.get_one(RfpTicket, _number(ticket_id)).raw_pdf_path
        result = get_intake_graph().invoke({"ticket_id": ticket_id, "pdf": path.read_bytes()}, _config())
        if result.get("handoff"):
            start_drafting(ticket_id)


def start_drafting(ticket_id: str) -> None:
    _jobs.submit(run_drafting, ticket_id)


def run_drafting(ticket_id: str) -> None:
    """Parte 2, desde el handoff guardado: no se vuelve a leer el PDF. En un reintento, solo los
    departamentos que faltan."""
    with _guarded(ticket_id):
        with Session(database.engine) as session:
            ticket = session.get_one(RfpTicket, _number(ticket_id))
            handoff, missing = Handoff.model_validate(ticket.handoff), _unfinished(session, ticket.id)
        if missing:
            get_drafting_graph().invoke({"ticket_id": ticket_id, "handoff": handoff, "only": missing}, _config())
        with Session(database.engine) as session:
            stuck = session.exec(select(DepartmentSection).where(
                DepartmentSection.ticket_id == _number(ticket_id),
                DepartmentSection.section_status == SectionStatus.NEEDS_HUMAN_REVIEW.value,
            )).first()
        if stuck is not None:
            SqlStore().set_status(ticket_id, Status.NEEDS_HUMAN_REVIEW)


# --- Consulta ------------------------------------------------------------------------------------------


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)  # SQLite no guarda la zona


def _is_running(session: Session, ticket: RfpTicket) -> bool:
    if ticket.failed or ticket.raw_pdf_path is None:
        return False
    return ticket.status in _ANALYZING or (ticket.status in _WRITING and bool(_unfinished(session, ticket.id)))


def _summary(session: Session, ticket: RfpTicket, rfp: Rfp) -> TicketSummary:
    return TicketSummary(
        ticket_id=ticket.ticket_id, status=ticket.status, status_reason=ticket.status_reason,
        failed=ticket.failed, running=_is_running(session, ticket), file_name=ticket.file_name, client_name=rfp.client_name,
        client_hq=rfp.client_hq, services_requested=rfp.services_requested,
        created_at=_utc(ticket.created_at), updated_at=_utc(ticket.updated_at),
    )


def list_tickets(session: Session, limit: int = 20) -> list[TicketSummary]:
    query = select(RfpTicket, Rfp).join(Rfp).order_by(col(RfpTicket.id).desc()).limit(limit)
    return [_summary(session, ticket, rfp) for ticket, rfp in session.exec(query).all()]


def read_ticket(session: Session, ticket_id: str) -> TicketDetail | None:
    ticket = session.get(RfpTicket, _number(ticket_id) or 0)
    if ticket is None:
        return None
    rfp = session.get_one(Rfp, ticket.rfp_id)
    order = [d.value for d in DEPARTMENTS]
    rows = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket.id)).all()
    handoff = ticket.handoff or {}
    return TicketDetail(
        **_summary(session, ticket, rfp).model_dump(),
        scope=rfp.scope, deadline=rfp.deadline, budget_range=rfp.budget_range,
        readability=rfp.readability, suspicious=rfp.suspicious,
        summary=handoff.get("summary"), open_questions=handoff.get("open_questions", []),
        sections=[
            SectionRead(
                **row.model_dump(include=set(SectionRead.model_fields)),
                department_name=DEPARTMENTS[row.department_id].name,
            )
            for row in sorted(rows, key=lambda r: order.index(r.department_id))
        ],
    )


def list_runs(session: Session, ticket_id: str) -> list[NodeRunRead]:
    query = select(RfpNodeRun).where(RfpNodeRun.ticket_id == (_number(ticket_id) or 0)).order_by(
        col(RfpNodeRun.started_at), col(RfpNodeRun.id)
    )
    return [NodeRunRead(**{**run.model_dump(), "started_at": _utc(run.started_at)}) for run in session.exec(query)]
