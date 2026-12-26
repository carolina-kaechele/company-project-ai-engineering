"""Alertas, borradores para proveedores y lo que enseña la pantalla."""
import logging
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app import database, money
from app.access_catalog import Department, department_id
from app.config import settings
from app.contract_models import (
    AlertRead,
    DoubtfulRow,
    MessageRead,
    Overview,
    PricedSupplier,
    SupplierAlert,
    SupplierDetail,
    SupplierMessage,
    SupplierSummary,
    TermRead,
)
from app.contracts import supervisor
from app.contracts.catalog import CEO_APPROVAL_EUR, EXPIRY_ALERTS, INCREASE_THRESHOLD, NOTICE_ALERT, TERM_NAMES, Term, Verdict
from app.contracts.ingest import _private
from app.contracts.legal import ContractSpecialist, ContractTools, spanish
from app.contracts.prices import PriceSpecialist, PriceTools, price_text
from app.contracts.scrub import scrub
from app.services import audit, email

logger = logging.getLogger(__name__)
# Los proveedores los lleva Javier Almeida, de Operaciones de Selección
OPERATIONS = department_id(Department.TALENT_SELECTION)
_ACTOR = audit.Actor.process(supervisor.NAME, "contracts")


# --- Alertas ----------------------------------------------------------------------------------


def _alert(session: Session, key: str, supplier_id: str, kind: str, message: str) -> None:
    try:
        with session.begin_nested():
            session.add(SupplierAlert(key=key, supplier_id=supplier_id, kind=kind, message=message))
    except IntegrityError:
        return
    session.commit()
    audit.record(_ACTOR, "supplier.alerted", "priced_supplier", supplier_id, department_id=OPERATIONS, kind=kind)
    try:
        email.send_notice(settings.OPERATIONS_APPROVER_EMAIL, "Proveedores", message)
    except Exception as error:  # la alerta ya está en la aplicación
        logger.warning("No se ha podido enviar una alerta de proveedor (%s)", type(error).__name__)


def check_alerts(today: date | None = None) -> None:
    """Subidas, vencimientos y fechas límite. Cada una avisa una sola vez."""
    today = today or date.today()
    with Session(database.engine, expire_on_commit=False) as session:
        known = set(session.exec(select(SupplierAlert.key)).all())
        prices, contracts = PriceTools(session), ContractTools(session)
        for supplier in session.exec(select(PricedSupplier)).all():
            change = prices.change(supplier.id)
            if change and change[2] > 0 and (key := f"{supplier.id}:increase:{change[1].month}") not in known:
                findings = supervisor.review_increase(session, supplier.id, today)
                verdict = findings[1].verdict
                # Una subida pequeña que el contrato prohíbe también es una alerta
                if change[2] > INCREASE_THRESHOLD or verdict is Verdict.NOT_ALLOWED:
                    _alert(session, key, supplier.id, "increase", " ".join(f.text for f in findings))
            contract = contracts.contract(supplier.id)
            if contract is None:
                continue
            expiry, limit = contracts.expiry(contract.id), contracts.cancel_before(contract.id)
            if expiry and today <= expiry:
                # Solo la más cercana: a 25 días no hace falta también la de 90
                window = next((days for days in EXPIRY_ALERTS if (expiry - today).days <= days), None)
                if window and (key := f"{contract.id}:expiry:{expiry}:{window}") not in known:
                    _alert(session, key, supplier.id, "expiry",
                           f"El contrato de {supplier.name} vence el {spanish(expiry)}, dentro de {(expiry - today).days} días.")
            if limit and timedelta(0) <= limit - today <= timedelta(days=NOTICE_ALERT):
                if (key := f"{contract.id}:notice:{limit}") not in known:
                    _alert(session, key, supplier.id, "notice",
                           f"El {spanish(limit)} es el último día para avisar a {supplier.name} de que no se renueva el contrato.")


# --- Borradores para proveedores ---------------------------------------------------------------------


class PrivateData(Exception):
    """El borrador lleva datos bancarios o personales."""


def needed_approvers(session: Session, supplier_id: str) -> list[str]:
    """Javier, y además la CEO si el contrato vale más de 150.000 EUR al año."""
    tools = ContractTools(session)
    contract, approvers = tools.contract(supplier_id), [settings.OPERATIONS_APPROVER_EMAIL]
    if contract:
        value = tools.annual_value(contract.id)
        # Si el valor no consta o es dudoso, se pide la firma: es lo que no se puede deshacer
        if value is None or money.to_eur(*value) > CEO_APPROVAL_EUR:
            approvers.append(settings.CEO_EMAIL)
    return approvers


def draft_message(session: Session, supplier_id: str, extra: str | None) -> SupplierMessage:
    supplier = session.get_one(PricedSupplier, supplier_id)
    extra, excluded = scrub(session, extra) if extra else ("", False)
    if extra and _private("", extra):
        raise PrivateData
    message = SupplierMessage(
        supplier_id=supplier_id, body=_body(session, supplier, extra), excluded=excluded,
        approvers=needed_approvers(session, supplier_id),
    )
    session.add(message)
    session.commit()
    session.refresh(message)
    audit.record(_ACTOR, "supplier.message_drafted", "supplier_message", message.id, department_id=OPERATIONS, supplier=supplier_id)
    return message


def _body(session: Session, supplier: PricedSupplier, extra: str) -> str:
    """En el idioma del proveedor. Solo precios de ese proveedor y su propio contrato."""
    english = supplier.country == "Estados Unidos"
    change = PriceTools(session).change(supplier.id)
    review = supervisor.Specialists(session).run(supervisor.Task(action="contracts.increase", supplier_id=supplier.id))
    clause = review.clauses[0] if review.clauses else None
    quote = clause.quote.rstrip(".") if clause else ""
    lines = [f"Hello {supplier.name} team," if english else f"Hola, equipo de {supplier.name}:"]
    if change and change[2] > 0:
        before, after, percent = change
        old, new = (price_text(r.unit_price, r.currency) for r in (before, after))
        if english:
            old, new = (f"{r.currency} {r.unit_price:,.2f}" for r in (before, after))
            lines.append(f"In {after.month} the price of {after.product} went from {old} to {new}, an increase of {percent}%.")
        else:
            lines.append(f"En {after.month} el precio de {after.product.lower()} ha pasado de {old} a {new}, un {money.percent(percent)} más.")
        if review.verdict is Verdict.NOT_ALLOWED and clause:
            lines.append(
                f"Clause {clause.clause} of our contract {clause.contract_id} does not allow it: \"{quote}\". "
                "Please correct the price and confirm it in writing." if english else
                f"La cláusula {clause.clause} de nuestro contrato {clause.contract_id} no lo permite: «{quote}». "
                "Os pedimos que corrijáis el precio y nos lo confirméis por escrito."
            )
        else:
            lines.append("We would like to review the terms before accepting it." if english
                         else "Nos gustaría revisar las condiciones antes de aceptarlo.")
    else:
        lines.append("We would like to review the terms of our agreement." if english else "Nos gustaría revisar las condiciones de nuestro acuerdo.")
    if extra:
        lines.append(extra)
    lines.append("Kind regards,\nOperations, Nexova Solutions" if english else "Un saludo,\nOperaciones, Nexova Solutions")
    return "\n\n".join(lines)


def decide_message(session: Session, message: SupplierMessage, user_email: str, action: str, comment: str | None) -> None:
    if action == "reject":
        message.status, message.comment = "rejected", comment
    else:
        message.approved_by = [*message.approved_by, user_email]
        if set(message.approvers) <= set(message.approved_by):
            message.status = "approved"
    session.add(message)
    session.commit()


def can_decide(message: SupplierMessage, user_email: str) -> bool:
    return message.status == "pending" and user_email in message.approvers and user_email not in message.approved_by


# --- Consulta ------------------------------------------------------------------------------------------


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=value.tzinfo or UTC)


def summary(session: Session, supplier: PricedSupplier) -> SupplierSummary:
    prices, contracts = PriceTools(session), ContractTools(session)
    records, change, contract = prices.records(supplier.id), prices.change(supplier.id), contracts.contract(supplier.id)
    verdict = None
    if change and change[2] > 0:
        accumulated = prices.accumulated(supplier.id)
        verdict = ContractSpecialist(contracts).increase(supplier.id, change[2], accumulated and accumulated.value).verdict
    return SupplierSummary(
        id=supplier.id, name=supplier.name, country=supplier.country, category=supplier.category,
        price=f"{price_text(records[-1].unit_price, records[-1].currency)} por {records[-1].unit}" if records else None,
        change=money.percent(change[2], sign=True) if change and change[2] else None, verdict=verdict,
        contract_id=contract and contract.id, expires_on=contract and contracts.expiry(contract.id),
        cancel_before=contract and contracts.cancel_before(contract.id),
    )


def overview(session: Session) -> Overview:
    suppliers = session.exec(select(PricedSupplier).order_by(col(PricedSupplier.id))).all()
    names = {s.id: s.name for s in suppliers}
    alerts = session.exec(select(SupplierAlert).order_by(col(SupplierAlert.created_at).desc()).limit(50)).all()
    return Overview(
        suppliers=[summary(session, s) for s in suppliers],
        alerts=[
            AlertRead(supplier_id=a.supplier_id, supplier_name=names[a.supplier_id], kind=a.kind, message=a.message,
                      created_at=_utc(a.created_at))
            for a in alerts
        ],
        doubtful_rows=[f"{r.source}: {r.reason}" for r in session.exec(select(DoubtfulRow)).all()],
    )


def read_message(message: SupplierMessage, user_email: str) -> MessageRead:
    return MessageRead(**{
        **message.model_dump(), "created_at": _utc(message.created_at), "can_decide": can_decide(message, user_email),
    })


def detail(session: Session, supplier: PricedSupplier, user_email: str) -> SupplierDetail:
    contracts = ContractTools(session)
    contract = contracts.contract(supplier.id)
    terms = contracts.terms(contract.id) if contract else {}
    messages = session.exec(
        select(SupplierMessage).where(SupplierMessage.supplier_id == supplier.id).order_by(col(SupplierMessage.id).desc())
    ).all()
    return SupplierDetail(
        **summary(session, supplier).model_dump(),
        history=PriceSpecialist(PriceTools(session)).history(supplier.id).figures,
        terms=[
            TermRead(kind=kind, name=TERM_NAMES[kind], **terms[kind].model_dump(include={"status", "clause", "page", "quote", "reason"}))
            for kind in Term if kind in terms
        ],
        review=supervisor.review_increase(session, supplier.id),
        messages=[read_message(m, user_email) for m in messages],
    )
