"""Tickets de RFP: alta, consulta y arranque del flujo (data/pipelines/rfp_intake).

La API no tiene lógica de agentes: guarda el PDF, lanza el grafo en segundo plano y consulta.
"""
import logging
import os
import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlmodel import Session, col, func, select, update

from app import database
from app.agent.guardrails import find_injection
from app.rfp_models import (
    EVENT_STATUS,
    ConflictRead,
    DecisionCreate,
    DepartmentSection,
    FinalDocumentRead,
    NodeRunRead,
    ReviewItem,
    Rfp,
    RfpFinalDocument,
    RfpNodeRun,
    RfpTicket,
    RfpTicketCreate,
    RfpTicketEvent,
    SectionRead,
    TicketDetail,
    TicketSummary,
)
from app.services.pubsub import pubsub
from data.pipelines.rfp_intake import approval
from data.pipelines.rfp_intake.document import DocumentError
from data.pipelines.rfp_intake.drafting import get_drafting_graph
from data.pipelines.rfp_intake.intake import get_intake_graph
from data.pipelines.rfp_intake.llm import AgentError
from data.pipelines.rfp_intake.runtime import Runtime
from data.pipelines.rfp_intake.schemas import (
    DEPARTMENTS,
    ApprovalStatus,
    Conflict,
    Decision,
    DepartmentId,
    Draft,
    EvaluationResult,
    FinalDocument,
    Handoff,
    Metadata,
    Section,
    SectionRecord,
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
_WRITING = {
    Status.ANALISIS_COMPLETO, Status.GENERANDO_BORRADOR, Status.EN_EVALUACION, Status.NEEDS_HUMAN_REVIEW,
}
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
            # Con los borradores listos, solo faltaba abrir las aprobaciones: también se reintenta
            if ticket.status in _ANALYZING | _WRITING:
                ticket.failed, ticket.status_reason = True, "El trabajo se interrumpió"
                session.add(ticket)
        # Una decisión a medias se vuelve a pedir: su efecto podría haberse quedado sin aplicar
        deciding = session.exec(select(DepartmentSection).where(
            DepartmentSection.approval_status == ApprovalStatus.DECIDING.value
        )).all()
        pairs = [(f"tkt_{row.ticket_id:04d}", row.department_id) for row in deciding]
        session.commit()
    for ticket_id, department in pairs:
        _restart_review(ticket_id, department, "El trabajo se interrumpió: vuelve a decidir")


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
            row.section_status = status.value
            row.iterations = iteration or row.iterations  # 0: lo ha corregido una persona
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

    def load_handoff(self, ticket_id: str) -> Handoff:
        with Session(database.engine) as session:
            return Handoff.model_validate(session.get_one(RfpTicket, _number(ticket_id)).handoff)

    def load_sections(self, ticket_id: str) -> list[SectionRecord]:
        with Session(database.engine) as session:
            return [
                SectionRecord(
                    department_id=row.department_id, draft=row.draft_content, evaluation=row.evaluation_results,
                    approval_status=row.approval_status, approver=row.approver,
                )
                for row in _sections(session, _number(ticket_id))
            ]

    def set_approval(
        self, ticket_id: str, department_id: DepartmentId, status: ApprovalStatus,
        approver: str | None = None, message: str | None = None,
    ) -> None:
        with Session(database.engine) as session:
            [row] = [s for s in _sections(session, _number(ticket_id)) if s.department_id == department_id]
            row.approval_status, row.approver, row.review_message = status.value, approver, message
            row.approved_at = datetime.now(UTC) if status is ApprovalStatus.APPROVED else None
            session.add(row)
            session.commit()

    def save_conflicts(self, ticket_id: str, conflicts: list[Conflict]) -> None:
        def change(_session, ticket: RfpTicket, _rfp) -> None:
            ticket.conflicts = [c.model_dump(mode="json") for c in conflicts]

        self._update(ticket_id, change)

    def save_final_document(self, ticket_id: str, document: FinalDocument) -> None:
        with Session(database.engine) as session:
            session.merge(RfpFinalDocument(
                ticket_id=_number(ticket_id), generated_at=datetime.now(UTC),
                **document.model_dump(mode="json", include={"sections", "currency", "to_confirm", "markdown"}),
            ))
            session.commit()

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
            stuck = any(
                row.section_status == SectionStatus.NEEDS_HUMAN_REVIEW for row in _sections(session, _number(ticket_id))
            )
        if stuck:
            SqlStore().set_status(ticket_id, Status.NEEDS_HUMAN_REVIEW)
        start_approval(ticket_id)


# --- Parte 3: aprobación ----------------------------------------------------------------------

# Dos departamentos pueden firmar a la vez: el cierre de un ticket va de uno en uno
_closing_locks: dict[str, Lock] = defaultdict(Lock)


@lru_cache(maxsize=1)
def _approval_graphs():
    """(revisión de un departamento, cierre). Checkpoints en disco, como los del agente de soporte."""
    database.DATA_DIR.mkdir(parents=True, exist_ok=True)
    saver = SqliteSaver(sqlite3.connect(database.DATA_DIR / "rfp-checkpoints.sqlite", check_same_thread=False))
    return approval.build_review_graph(saver), approval.build_closing_graph(saver)


def _thread(name: str) -> dict:
    return {"configurable": {"runtime": _runtime(), "thread_id": name}}


def start_approval(ticket_id: str) -> None:
    _jobs.submit(run_approval, ticket_id)


def run_approval(ticket_id: str) -> None:
    """Abre la Parte 3: primero los conflictos, después pregunta a cada responsable."""
    with _guarded(ticket_id):
        _close(ticket_id)
        SqlStore().set_status(ticket_id, Status.ESPERANDO_APROBACION)


def _close(ticket_id: str) -> None:
    """Busca conflictos y, si está todo firmado, genera el documento. Después vuelve a preguntar a
    quien tenga algo que revisar: una sección nueva, o una cuya firma anuló el árbitro."""
    reviews, closing = _approval_graphs()
    with _closing_locks[ticket_id]:
        with Session(database.engine) as session:
            if session.get_one(RfpTicket, _number(ticket_id)).status == Status.TERMINADO:
                return
        closing.invoke({"ticket_id": ticket_id}, _thread(approval.closing_thread(ticket_id)))
        with Session(database.engine) as session:
            rows = [(r.department_id, r.approval_status, r.review_message) for r in _sections(session, _number(ticket_id))]
        for department, status, message in rows:
            waiting = reviews.get_state(_thread(approval.review_thread(ticket_id, department))).next
            if status is None or (status == ApprovalStatus.PENDING and not waiting):
                _restart_review(ticket_id, department, message)


def _restart_review(ticket_id: str, department: str, message: str | None) -> None:
    reviews, _ = _approval_graphs()
    thread = approval.review_thread(ticket_id, department)
    reviews.checkpointer.delete_thread(thread)
    reviews.invoke({"ticket_id": ticket_id, "department_id": department, "rounds": 0, "message": message}, _thread(thread))


def decide(ticket_id: str, department: DepartmentId, data: DecisionCreate, approver: str) -> bool:
    """Reanuda el hilo de ese departamento con la decisión. False si ya no estaba esperando."""
    decision = Decision(approver=approver, **data.model_dump())  # ValidationError: falta el motivo
    with Session(database.engine) as session:
        # En una sola operación: dos clics, o dos personas, no deciden dos veces
        taken = session.exec(update(DepartmentSection).where(
            col(DepartmentSection.ticket_id) == (_number(ticket_id) or 0),
            col(DepartmentSection.department_id) == department.value,
            col(DepartmentSection.approval_status) == ApprovalStatus.PENDING.value,
        ).values(approval_status=ApprovalStatus.DECIDING.value)).rowcount
        session.commit()
    if not taken:
        return False
    _jobs.submit(_apply, ticket_id, department.value, decision.model_dump())
    return True


def _apply(ticket_id: str, department: str, decision: dict) -> None:
    reviews, _ = _approval_graphs()
    try:
        reviews.invoke(Command(resume=decision), _thread(approval.review_thread(ticket_id, department)))
        _close(ticket_id)
    except Exception:
        logger.exception("RFP %s: no se ha podido aplicar la decisión de %s", ticket_id, department)
        _restart_review(ticket_id, department, "No se ha podido aplicar tu decisión. Vuelve a decidir")


def reopen(ticket_id: str, department: DepartmentId, comment: str) -> bool:
    """Ventas reabre una sección rechazada y dice qué tiene que cambiar. False si no lo está."""
    with Session(database.engine) as session:
        taken = session.exec(update(DepartmentSection).where(
            col(DepartmentSection.ticket_id) == (_number(ticket_id) or 0),
            col(DepartmentSection.department_id) == department.value,
            col(DepartmentSection.approval_status) == ApprovalStatus.REJECTED.value,
        ).values(approval_status=ApprovalStatus.DECIDING.value)).rowcount
        session.commit()
    if taken:
        _jobs.submit(_restart_review, ticket_id, department.value, f"Ventas lo ha reabierto: {comment}")
    return bool(taken)


# --- Consulta ------------------------------------------------------------------------------------------


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)  # SQLite no guarda la zona


def _sections(session: Session, number: int) -> list[DepartmentSection]:
    """En el orden del BRIEFING."""
    order = [d.value for d in DEPARTMENTS]
    rows = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == number)).all()
    return sorted(rows, key=lambda row: order.index(row.department_id))


def _is_running(session: Session, ticket: RfpTicket) -> bool:
    if ticket.failed or ticket.raw_pdf_path is None:
        return False
    if ticket.status in _ANALYZING | _WRITING:
        return True
    return any(row.approval_status == ApprovalStatus.DECIDING for row in _sections(session, ticket.id))


def _section_read(row: DepartmentSection) -> SectionRead:
    fields = row.model_dump(include=set(SectionRead.model_fields))
    if row.approved_at:
        fields["approved_at"] = _utc(row.approved_at)
    return SectionRead(**fields, department_name=DEPARTMENTS[row.department_id].name)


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
    handoff = ticket.handoff or {}
    return TicketDetail(
        **_summary(session, ticket, rfp).model_dump(),
        scope=rfp.scope, deadline=rfp.deadline, budget_range=rfp.budget_range,
        readability=rfp.readability, suspicious=rfp.suspicious,
        summary=handoff.get("summary"), open_questions=handoff.get("open_questions", []),
        sections=[_section_read(row) for row in _sections(session, ticket.id)],
        conflicts=[ConflictRead(**c) for c in ticket.conflicts or []],
    )


def list_reviews(session: Session, departments: list[DepartmentId]) -> list[ReviewItem]:
    """Lo que tienen por decidir esos departamentos, lo más antiguo primero."""
    query = select(DepartmentSection, RfpTicket, Rfp).join(
        RfpTicket, col(DepartmentSection.ticket_id) == RfpTicket.id
    ).join(Rfp).where(
        col(DepartmentSection.department_id).in_([d.value for d in departments]),
        col(DepartmentSection.approval_status).in_([ApprovalStatus.PENDING.value, ApprovalStatus.DECIDING.value]),
    ).order_by(col(RfpTicket.id))
    return [
        ReviewItem(
            ticket_id=ticket.ticket_id, client_name=rfp.client_name, client_hq=rfp.client_hq, deadline=rfp.deadline,
            summary=(ticket.handoff or {}).get("summary"), ticket_failed=ticket.failed, section=_section_read(row),
        )
        for row, ticket, rfp in session.exec(query).all()
    ]


def read_document(session: Session, ticket_id: str) -> FinalDocumentRead | None:
    found = session.get(RfpFinalDocument, _number(ticket_id) or 0)
    if found is None:
        return None
    return FinalDocumentRead(**{**found.model_dump(), "ticket_id": ticket_id, "generated_at": _utc(found.generated_at)})


def list_runs(session: Session, ticket_id: str) -> list[NodeRunRead]:
    query = select(RfpNodeRun).where(RfpNodeRun.ticket_id == (_number(ticket_id) or 0)).order_by(
        col(RfpNodeRun.started_at), col(RfpNodeRun.id)
    )
    return [NodeRunRead(**{**run.model_dump(), "started_at": _utc(run.started_at)}) for run in session.exec(query)]
