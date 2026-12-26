"""Cuándo se hace el cierre, quién lo revisa y a quién se manda."""
import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Lock

from sqlmodel import Session, col, func, select

from app import database
from app.audit_models import AuditEntry
from app.closing import agent, ingest, render
from app.closing.calc import Ledger
from app.closing.catalog import due_at, month_name, previous_month
from app.closing_models import CloseReport, Report, ReportStatus
from app.config import settings
from app.services import audit, email

logger = logging.getLogger(__name__)
AGENT = audit.Actor.process(agent.NAME, "closing")
_jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="closing")
_lock = Lock()
_running: set[str] = set()


def is_reviewer(user_email: str) -> bool:
    """Tom Reeves. Es una persona, no un rol: un administrador tampoco puede."""
    return user_email == settings.CLOSE_REVIEWER_EMAIL


def is_recipient(user_email: str) -> bool:
    return user_email in settings.CLOSE_RECIPIENTS


# --- Hacer el cierre ---------------------------------------------------------------------------


def figures_hash(report: Report) -> str:
    """Huella de las cifras. No incluye los textos: dos cierres de los mismos datos dan la misma."""
    figures = report.model_dump(mode="json", include={"month", "lines", "totals"})
    return hashlib.sha256(json.dumps(figures, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def generate(month: str, comments: str = "") -> CloseReport:
    """Una versión nueva del informe, pendiente de revisar."""
    with Ledger.open(month) as ledger:
        report = agent.run(ledger, ingest.client_names(month), comments)
    with Session(database.engine, expire_on_commit=False) as session:
        version = (session.exec(select(func.max(CloseReport.version)).where(CloseReport.month == month)).one() or 0) + 1
        row = CloseReport(
            month=month, version=version, content=report.model_dump(mode="json"), figures_hash=figures_hash(report),
            markdown=render.markdown(report, version),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
    audit.record(AGENT, "close.generated", "close_report", row.id, month=month, version=version,
                 deviations=len(report.explanations), missing=len(report.missing))
    _notify_reviewer(f"El cierre de {month_name(month)} (versión {version}) está listo para que lo revises.")
    return row


def _notify_reviewer(message: str) -> None:
    try:
        email.send_notice(settings.CLOSE_REVIEWER_EMAIL, "Cierre mensual", message)
    except Exception as error:  # el informe ya está en la aplicación
        logger.warning("No se ha podido avisar a quien revisa el cierre (%s)", type(error).__name__)


def start(month: str, comments: str = "") -> bool:
    """En segundo plano. False si ya se está haciendo."""
    with _lock:
        if month in _running:
            return False
        _running.add(month)
    _jobs.submit(_run, month, comments)
    return True


def _run(month: str, comments: str) -> None:
    try:
        generate(month, comments)
    except Exception:
        logger.exception("No se ha podido hacer el cierre de %s", month)
    finally:
        with _lock:
            _running.discard(month)


def running() -> bool:
    return bool(_running)


def run_due(now: datetime | None = None) -> None:
    """El tercer día hábil a las 06:00. Si faltan los datos, avisa una vez y espera a que lleguen."""
    now = now or datetime.now(UTC)
    month = previous_month(now.date())
    if now < due_at(month):
        return
    with Session(database.engine) as session:
        last = session.exec(select(CloseReport).where(CloseReport.month == month).order_by(col(CloseReport.version).desc())).first()
        if last is not None and last.status != ReportStatus.REJECTED:
            return
        comments = last.comment if last else ""  # rechazado, y la versión nueva no llegó a hacerse
        warned = session.exec(select(AuditEntry.id).where(
            AuditEntry.action == "close.data_missing", AuditEntry.resource_id == month
        )).first()
    with Ledger.open(month) as ledger:
        ready = ledger.has_data()
    if ready:
        start(month, comments)
    elif not warned:
        audit.record(AGENT, "close.data_missing", "close_report", month)
        _notify_reviewer(f"No se puede hacer el cierre de {month_name(month)}: todavía no hay datos.")


def next_run(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    due = due_at(previous_month(now.date()))
    return due if due > now else due_at(f"{now:%Y-%m}")


# --- Revisar y distribuir -----------------------------------------------------------------------------


def review(session: Session, row: CloseReport, reviewer: str, action: str, comment: str | None) -> None:
    row.status = (ReportStatus.APPROVED if action == "approve" else ReportStatus.REJECTED).value
    row.reviewed_by, row.reviewed_at, row.comment = reviewer, datetime.now(UTC), comment
    session.add(row)
    session.commit()
    if action == "approve":
        _jobs.submit(distribute, row.id)
    else:
        start(row.month, comment or "")


def distribute(report_id: int) -> None:
    """Manda el informe a quien falte. Es la única salida, y solo deja pasar uno aprobado."""
    with Session(database.engine) as session:
        row = session.get_one(CloseReport, report_id)
        if row.status != ReportStatus.APPROVED:
            raise PermissionError("Este informe no está aprobado")
        for address in settings.CLOSE_RECIPIENTS:
            if address in row.delivered_to:
                continue
            try:
                email.send_notice(address, f"Cierre de {month_name(row.month)}", row.markdown)
            except Exception as error:
                logger.warning("No se ha podido enviar el cierre a un destinatario (%s)", type(error).__name__)
                continue
            row.delivered_to = [*row.delivered_to, address]
            session.add(row)
            session.commit()
            audit.record(AGENT, "close.distributed", "close_report", row.id, recipient=address)


def resume_distribution() -> None:
    """Los envíos que fallaron o se quedaron a medias."""
    with Session(database.engine) as session:
        approved = session.exec(select(CloseReport).where(CloseReport.status == ReportStatus.APPROVED.value)).all()
        pending = [row.id for row in approved if set(settings.CLOSE_RECIPIENTS) - set(row.delivered_to)]
    for report_id in pending:
        _jobs.submit(distribute, report_id)
