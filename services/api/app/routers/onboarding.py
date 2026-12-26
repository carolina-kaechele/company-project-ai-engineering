"""Incorporaciones. Tres públicos: RR. HH., el responsable directo y la persona que entra."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, col, select

from app.access_catalog import Capability, department_id
from app.agent.guardrails import find_injection, sanitize
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.deps import limit_llm
from app.onboarding import service
from app.onboarding.catalog import POSITIONS, STAGES, WaitingFor
from app.onboarding_models import (
    AnswersCreate,
    DecisionCreate,
    MyOnboarding,
    Onboarding,
    OnboardingCreate,
    OnboardingDetail,
    OnboardingQuestion,
    OnboardingSummary,
    PaperworkCreate,
    QuestionCreate,
    ReplyCreate,
)
from app.permissions import Access, access_of, get_access, require_in
from app.sensitive import find_sensitive
from app.services.users import get_user_by_email

router = APIRouter(prefix="/onboarding", tags=["onboarding"])
_hr = require_in(service.HR, Capability.CREATE)
_NOT_FOUND = HTTPException(status_code=404, detail="Esa incorporación no existe")


def _safe(text: str) -> str:
    """El texto libre pasa por aquí antes de guardarse o de llegar a un modelo."""
    clean = sanitize(text)
    if find_sensitive(clean):
        raise HTTPException(422, "No escribas aquí documentos de identidad, datos bancarios ni salarios")
    return clean


def _get(session: Session, onboarding_id: int, access: Access) -> Onboarding:
    row = session.get(Onboarding, onboarding_id)
    if row is None or not (access.sees(service.HR) or service.manages(access.user, row)):
        raise _NOT_FOUND
    return row


def _get_mine(session: Session, access: Access) -> Onboarding:
    row = session.exec(select(Onboarding).where(Onboarding.hire_user_id == access.user["id"])).first()
    if row is None:
        raise _NOT_FOUND
    return row


def _ensure_free(session: Session, row: Onboarding, stage: str | None = None) -> None:
    """409 si la pantalla de quien pide se ha quedado atrás."""
    if row.closed_at is not None:
        raise HTTPException(409, "Esta incorporación ya ha terminado")
    if stage is not None and (row.stage != stage or service.is_running(session, row.id)):
        raise HTTPException(409, "Esta etapa ha cambiado. Vuelve a cargar la página")


# --- La persona incorporada -------------------------------------------------------------------


@router.get("/me", response_model=MyOnboarding | None)
def read_mine(access: Access = Depends(get_access), session: Session = Depends(get_db)):
    row = session.exec(select(Onboarding).where(Onboarding.hire_user_id == access.user["id"])).first()
    return row and service.mine(session, row, access.user)


@router.post("/me/answers", status_code=202)
def answer_check(body: AnswersCreate, access: Access = Depends(get_access), session: Session = Depends(get_db)) -> dict:
    """Las respuestas de una comprobación. Las corrige el agente, con las del material oficial."""
    row = _get_mine(session, access)
    _ensure_free(session, row, body.stage)
    if row.waiting_for != WaitingFor.HIRE or row.attempt != body.attempt:
        raise HTTPException(409, "Esta comprobación ya no está abierta. Vuelve a cargar la página")
    service.send_answers(session, row, body.answers)
    return {"id": row.id}


@router.post("/me/questions", status_code=202, dependencies=[Depends(limit_llm)])
def ask_question(body: QuestionCreate, access: Access = Depends(get_access), session: Session = Depends(get_db)) -> dict:
    """Una duda. Se contesta con el material oficial o pasa a RR. HH."""
    row = _get_mine(session, access)
    _ensure_free(session, row)
    question = _safe(body.question)
    if find_injection(question):
        raise HTTPException(422, "Escribe una duda sobre tu incorporación")
    return {"id": service.ask(session, row, question).id}


# --- RR. HH. y responsables ---------------------------------------------------------------------


@router.get("/positions")
def read_positions(_access: Access = Depends(_hr)) -> list[dict]:
    return [
        {"code": code, "name": name, "department_id": department_id(department)}
        for code, (name, department) in POSITIONS.items()
    ]


@router.get("", response_model=list[OnboardingSummary])
def read_all(access: Access = Depends(get_access), session: Session = Depends(get_db)):
    """RR. HH. las ve todas. Un responsable, las de su gente."""
    rows = session.exec(select(Onboarding).order_by(col(Onboarding.id).desc())).all()
    if not access.sees(service.HR):
        rows = [row for row in rows if service.manages(access.user, row)]
    return [service.summary(session, row) for row in rows]


@router.post("", response_model=OnboardingSummary, status_code=201)
def create(
    body: OnboardingCreate, access: Access = Depends(_hr), session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
):
    needed = department_id(POSITIONS[body.position][1])
    hire, manager = get_user_by_email(body.email), get_user_by_email(body.manager_email)
    if hire is None or access_of(hire).department_id != needed:
        raise HTTPException(422, "La persona necesita antes una cuenta en el departamento de su puesto")
    if (
        manager is None or manager["id"] == hire["id"] or access_of(manager).department_id != needed
        or not access_of(manager).can(Capability.UPDATE)
    ):
        raise HTTPException(422, "El responsable directo tiene que ser supervisor de ese departamento")
    if session.exec(select(Onboarding.id).where(Onboarding.hire_user_id == hire["id"])).first():
        raise HTTPException(409, "Esa persona ya tiene una incorporación")
    row = service.create(session, hire, manager, body)
    auditor.record("onboarding.created", "onboarding", row.id, department_id=service.HR, position=body.position)
    return service.summary(session, row)


@router.get("/{onboarding_id}", response_model=OnboardingDetail)
def read_one(onboarding_id: int, access: Access = Depends(get_access), session: Session = Depends(get_db)):
    row = _get(session, onboarding_id, access)
    return service.detail(session, row, access.user, tuple(WaitingFor))


@router.post("/{onboarding_id}/paperwork", status_code=202)
def confirm_paperwork(
    onboarding_id: int, body: PaperworkCreate, access: Access = Depends(_hr),
    session: Session = Depends(get_db), auditor: Auditor = Depends(get_auditor),
) -> dict:
    """RR. HH. marca un trámite como hecho. Solo su estado: el documento no pasa por aquí."""
    row = _get(session, onboarding_id, access)
    if row.hire_user_id == access.user["id"]:
        raise HTTPException(403, "No puedes confirmar tus propios trámites")
    _ensure_free(session, row, body.stage)
    service.send_paperwork(session, row)
    auditor.record("onboarding.paperwork_confirmed", "onboarding", row.id, department_id=service.HR, stage=body.stage)
    return {"id": row.id}


@router.post("/{onboarding_id}/decision", status_code=202)
def decide(
    onboarding_id: int, body: DecisionCreate, access: Access = Depends(get_access),
    session: Session = Depends(get_db), auditor: Auditor = Depends(get_auditor),
) -> dict:
    """«Tu función» la decide el responsable directo; el cierre, la responsable de RR. HH."""
    row = _get(session, onboarding_id, access)
    _ensure_free(session, row, body.stage)
    if row.waiting_for not in (WaitingFor.MANAGER, WaitingFor.PEOPLE_LEAD):
        raise HTTPException(409, "Todavía no hay nada que aprobar")
    if not service.may_decide(access.user, row):
        raise HTTPException(403, "Esta aprobación le corresponde a otra persona")
    service.send_decision(session, row, body.action, body.comment and _safe(body.comment))
    auditor.record(f"onboarding.{body.action}", "onboarding", row.id, department_id=service.HR, stage=body.stage)
    return {"id": row.id}


@router.post("/{onboarding_id}/access-requests")
def request_access(
    onboarding_id: int, access: Access = Depends(_hr), session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> dict:
    """Pide los accesos de su departamento. 409 con lo que falta si es antes de tiempo."""
    row = _get(session, onboarding_id, access)
    try:
        return {"systems": service.request_access(row.id, auditor.actor)}
    except service.AccessDenied as error:
        names = " y ".join(f"«{STAGES[stage].name}»" for stage in error.missing)
        raise HTTPException(409, f"No se pueden pedir accesos todavía. Falta completar {names}") from None


@router.post("/{onboarding_id}/questions/{question_id}/reply")
def reply(
    onboarding_id: int, question_id: int, body: ReplyCreate, access: Access = Depends(_hr),
    session: Session = Depends(get_db), auditor: Auditor = Depends(get_auditor),
) -> dict:
    row = _get(session, onboarding_id, access)
    asked = session.get(OnboardingQuestion, question_id)
    if asked is None or asked.onboarding_id != row.id or asked.status != "escalated":
        raise HTTPException(409, "Esa duda ya no está pendiente")
    asked.status, asked.answer, asked.source = "replied", _safe(body.answer), "Recursos Humanos"
    session.add(asked)
    session.commit()
    auditor.record("onboarding.question_replied", "onboarding", row.id, department_id=service.HR, question_id=question_id)
    return {"id": asked.id}
