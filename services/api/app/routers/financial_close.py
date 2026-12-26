"""Cierre financiero mensual. Quien revisa lo ve todo; los destinatarios, solo lo aprobado."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, col, select

from app.agent.guardrails import sanitize
from app.auditing import Auditor, get_auditor
from app.closing import service
from app.closing.calc import Ledger
from app.closing.catalog import BY_KEY
from app.closing_models import CloseOverview, CloseReport, RecordRead, ReportRead, ReportStatus, ReportSummary, ReviewCreate
from app.config import settings
from app.database import get_db
from app.permissions import Access, get_access

router = APIRouter(prefix="/financial-close", tags=["financial-close"])


def _reader(access: Access = Depends(get_access)) -> str:
    """Su correo. 403 si no es quien revisa ni un destinatario, tenga el rol que tenga."""
    me = access.user["email"]
    if not (service.is_reviewer(me) or service.is_recipient(me)):
        raise HTTPException(403, "Este informe es para la dirección")
    return me


def _get(report_id: int, me: str = Depends(_reader), session: Session = Depends(get_db)) -> CloseReport:
    row = session.get(CloseReport, report_id)
    if row is None or (row.status != ReportStatus.APPROVED and not service.is_reviewer(me)):
        raise HTTPException(404, "Ese informe no existe")
    return row


def _summary(row: CloseReport) -> dict:
    created = row.created_at.replace(tzinfo=row.created_at.tzinfo or UTC)
    return {**row.model_dump(include=set(ReportSummary.model_fields)), "created_at": created}


@router.get("", response_model=CloseOverview)
def read_overview(me: str = Depends(_reader), session: Session = Depends(get_db)):
    query = select(CloseReport).order_by(col(CloseReport.month).desc(), col(CloseReport.version).desc())
    if not service.is_reviewer(me):
        query = query.where(CloseReport.status == ReportStatus.APPROVED.value)
    return CloseOverview(
        reports=[
            # Los comentarios de la revisión no son para quien recibe el informe
            ReportSummary(**{**_summary(row), "comment": row.comment if service.is_reviewer(me) else None})
            for row in session.exec(query).all()
        ],
        next_run=service.next_run(datetime.now(UTC)), running=service.running(), can_review=service.is_reviewer(me),
    )


@router.get("/{report_id}", response_model=ReportRead)
def read_report(row: CloseReport = Depends(_get), me: str = Depends(_reader)):
    reviewer = service.is_reviewer(me)
    return ReportRead(**{
        **_summary(row), "comment": row.comment if reviewer else None, "report": row.content, "markdown": row.markdown,
        "reviewed_by": row.reviewed_by, "can_review": reviewer and row.status == ReportStatus.IN_REVIEW,
        "recipients": settings.CLOSE_RECIPIENTS if reviewer else [], "delivered_to": row.delivered_to if reviewer else [],
    })


@router.get("/{report_id}/records", response_model=list[RecordRead])
def read_records(line: str, row: CloseReport = Depends(_get), me: str = Depends(_reader)):
    """Los registros de los que sale una partida, también los dudosos. Solo para quien revisa."""
    if not service.is_reviewer(me):
        raise HTTPException(403, "Solo quien revisa el informe ve los registros")
    if line not in BY_KEY:
        raise HTTPException(404, "Esa partida no existe")
    with Ledger.open(row.month) as ledger:
        return [RecordRead(**entry.model_dump(include=set(RecordRead.model_fields))) for entry in ledger.entries(line)]


@router.post("/{report_id}/review", status_code=202)
def review(
    body: ReviewCreate, report_id: int, me: str = Depends(_reader), session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> dict:
    """Aprobar lo distribuye. Rechazar hace una versión nueva con los comentarios."""
    if not service.is_reviewer(me):
        raise HTTPException(403, "Solo lo aprueba la persona que revisa el cierre")
    row = session.get(CloseReport, report_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Ese informe no existe")
    if row.status != ReportStatus.IN_REVIEW:
        raise HTTPException(409, "Este informe ya se ha revisado")
    # El comentario puede nombrar a un cliente: al registro solo va la acción
    service.review(session, row, me, body.action, body.comment and sanitize(body.comment))
    auditor.record(f"close.{body.action}", "close_report", report_id, month=row.month, version=row.version)
    return {"id": report_id}
