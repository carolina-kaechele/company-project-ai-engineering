"""Precios y contratos de proveedores. Para Operaciones de Selección y para quien tiene que aprobar."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.access_catalog import Capability
from app.agent.guardrails import find_injection, sanitize
from app.auditing import Auditor, get_auditor
from app.contract_models import (
    Answer,
    Brief,
    MessageCreate,
    MessageDecision,
    MessageRead,
    Overview,
    PricedSupplier,
    QuestionCreate,
    SupplierDetail,
    SupplierMessage,
)
from app.contracts import service, supervisor
from app.contracts.scrub import scrub
from app.database import get_db
from app.deps import limit_llm
from app.permissions import Access, require_in
from app.sensitive import find_sensitive
from data.pipelines.rfp_intake.llm import AgentError

router = APIRouter(prefix="/supplier-contracts", tags=["supplier-contracts"])
_operations = require_in(service.OPERATIONS, Capability.UPDATE)


def _supplier(supplier_id: str, session: Session = Depends(get_db), _access: Access = Depends(_operations)) -> PricedSupplier:
    supplier = session.get(PricedSupplier, supplier_id)
    if supplier is None:
        raise HTTPException(404, "Ese proveedor no existe")
    return supplier


@router.get("", response_model=Overview)
def read_overview(_access: Access = Depends(_operations), session: Session = Depends(get_db)) -> Overview:
    return service.overview(session)


@router.post("/questions", response_model=Answer, dependencies=[Depends(limit_llm)])
def ask(
    body: QuestionCreate, _access: Access = Depends(_operations), session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> Answer:
    """Pregunta al supervisor. Lo que hable de candidatos o clientes se quita antes."""
    question = sanitize(body.question)
    if find_sensitive(question) or find_injection(question):
        raise HTTPException(422, "Escribe una pregunta sobre un proveedor, sin datos bancarios ni personales")
    question, excluded = scrub(session, question)
    try:
        answer = supervisor.ask(session, question)
    except AgentError:
        raise HTTPException(503, "El asistente no responde. Inténtalo de nuevo en unos minutos") from None
    auditor.record("supplier.asked", "priced_supplier", None, department_id=service.OPERATIONS)
    return answer.model_copy(update={"excluded": excluded})


@router.get("/{supplier_id}", response_model=SupplierDetail)
def read_supplier(
    supplier: PricedSupplier = Depends(_supplier), access: Access = Depends(_operations), session: Session = Depends(get_db)
) -> SupplierDetail:
    return service.detail(session, supplier, access.user["email"])


@router.get("/{supplier_id}/brief", response_model=Brief)
def read_brief(supplier: PricedSupplier = Depends(_supplier), session: Session = Depends(get_db)) -> Brief:
    """Resumen para renegociar. No usa el modelo."""
    return supervisor.build_brief(session, supplier.id)


@router.post("/{supplier_id}/messages", response_model=MessageRead, status_code=201)
def draft_message(
    body: MessageCreate, supplier: PricedSupplier = Depends(_supplier), access: Access = Depends(_operations),
    session: Session = Depends(get_db),
) -> MessageRead:
    """Prepara un borrador. No se envía: queda pendiente de aprobar."""
    try:
        message = service.draft_message(session, supplier.id, body.extra and sanitize(body.extra))
    except service.PrivateData:
        raise HTTPException(422, "Un mensaje a un proveedor no puede llevar datos bancarios ni personales") from None
    return service.read_message(message, access.user["email"])


@router.post("/messages/{message_id}/decision", response_model=MessageRead)
def decide_message(
    message_id: int, body: MessageDecision, access: Access = Depends(_operations), session: Session = Depends(get_db),
    auditor: Auditor = Depends(get_auditor),
) -> MessageRead:
    message, me = session.get(SupplierMessage, message_id, with_for_update=True), access.user["email"]
    if message is None:
        raise HTTPException(404, "Ese mensaje no existe")
    if message.status != "pending" or me in message.approved_by:
        raise HTTPException(409, "Este mensaje ya no está pendiente de tu decisión")
    if not service.can_decide(message, me):
        raise HTTPException(403, "Esta aprobación le corresponde a otra persona")
    service.decide_message(session, message, me, body.action, body.comment)
    auditor.record(f"supplier.message_{body.action}", "supplier_message", message.id, department_id=service.OPERATIONS)
    return service.read_message(message, me)
