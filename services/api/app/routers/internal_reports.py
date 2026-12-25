"""Notas internas por departamento (/internal-reports): la colección canónica del BRIEFING."""
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from tinydb import Query

from app.access_catalog import Capability
from app.auditing import Auditor, get_auditor
from app.database import departments_table, internal_reports_table
from app.deps import require_confirmation
from app.permissions import Access, get_access, require
from app.services.access import get_row

router = APIRouter(prefix="/internal-reports", tags=["internal-reports"])
R = Query()

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class ReportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    body: Body


class ReportCreate(ReportUpdate):
    """`department_id` es opcional: por defecto, el de quien crea la nota."""
    department_id: str | None = None


class ReportRead(BaseModel):
    id: str
    department_id: str
    title: str
    body: str
    created_by: str
    created_at: datetime


def new_report(department_id: str, title: str, body: str, created_by: str) -> dict:
    report = {
        "id": str(uuid4()), "department_id": department_id, "title": title, "body": body,
        "created_by": created_by, "created_at": datetime.now(UTC).isoformat(),
    }
    internal_reports_table.insert(report)
    return report


def _get(report_id: str, access: Access) -> dict:
    report = internal_reports_table.get(R.id == report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Nota no encontrada")
    access.ensure_department(report["department_id"])
    return dict(report)


@router.get("", response_model=list[ReportRead])
def list_reports(access: Access = Depends(require(Capability.READ))):
    """Las del departamento de quien pide; un admin, todas. Las más recientes primero."""
    reports = [r for r in internal_reports_table.all() if access.sees(r["department_id"])]
    return sorted(reports, key=lambda r: r["created_at"], reverse=True)


@router.post("", response_model=ReportRead, status_code=201)
def create_report(
    data: ReportCreate,
    access: Access = Depends(require(Capability.CREATE)),
    auditor: Auditor = Depends(get_auditor),
):
    department_id = data.department_id or access.department_id
    if department_id is None:
        raise HTTPException(status_code=403, detail="Todavía no tienes departamento: pídeselo a un admin")
    access.ensure_department(department_id)
    if get_row(departments_table, department_id) is None:
        raise HTTPException(status_code=422, detail="Ese departamento no existe")
    report = new_report(department_id, data.title, data.body, access.user["id"])
    auditor.record("internal_report.created", "internal_report", report["id"], department_id=department_id)
    return report


@router.get("/{report_id}", response_model=ReportRead)
def get_report(report_id: str, access: Access = Depends(require(Capability.READ))):
    return _get(report_id, access)


@router.put("/{report_id}", response_model=ReportRead)
def update_report(
    report_id: str,
    data: ReportUpdate,
    access: Access = Depends(require(Capability.UPDATE)),
    auditor: Auditor = Depends(get_auditor),
):
    report = _get(report_id, access)
    internal_reports_table.update(data.model_dump(), R.id == report_id)
    auditor.record(
        "internal_report.updated", "internal_report", report_id, department_id=report["department_id"]
    )
    return {**report, **data.model_dump()}


@router.delete(
    "/{report_id}", status_code=204,
    dependencies=[Depends(require(Capability.DELETE)), Depends(require_confirmation)],
)
def delete_report(
    report_id: str,
    access: Access = Depends(get_access),
    auditor: Auditor = Depends(get_auditor),
) -> None:
    report = _get(report_id, access)
    internal_reports_table.remove(R.id == report_id)
    auditor.record(
        "internal_report.deleted", "internal_report", report_id,
        department_id=report["department_id"], title=report["title"],
    )
