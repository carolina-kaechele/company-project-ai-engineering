"""Escritura, consulta y verificación del registro de auditoría."""
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, select

from app import database
from app.audit_models import ActorType, AuditEntry

GENESIS = "0" * 64
_HASHED = (
    "actor_type", "actor_id", "actor_name", "action", "resource_type", "resource_id",
    "department_id", "origin", "detail",
)
# Encadenar es leer el último hash y escribir: de uno en uno
_append_lock = Lock()
_PG_LOCK_KEY = 7_201_126


def _hash(entry: AuditEntry) -> str:
    # SQLite devuelve la fecha sin zona; siempre se guarda en UTC
    created = entry.created_at.replace(tzinfo=entry.created_at.tzinfo or UTC).astimezone(UTC)
    content = {"created_at": created.isoformat(), **{name: getattr(entry, name) for name in _HASHED}}
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{entry.prev_hash}{canonical}".encode()).hexdigest()


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: str
    name: str
    origin: str
    # Departamento por defecto de sus entradas
    department_id: str | None = None

    @classmethod
    def user(cls, user: dict, origin: str) -> "Actor":
        return cls(ActorType.USER, user["id"], user["email"], origin, user.get("department_id"))

    @classmethod
    def process(cls, name: str, origin: str) -> "Actor":
        return cls(ActorType.PROCESS, name, name, origin)


def record(
    actor: Actor, action: str, resource_type: str, resource_id: Any = None,
    *, department_id: str | None = None, created_at: datetime | None = None, **detail: Any,
) -> None:
    """Añade una entrada. Si no se puede escribir, lanza: una acción sensible sin rastro es
    un error que hay que ver, no algo que ignorar."""
    entry = AuditEntry(
        created_at=created_at or datetime.now(UTC),
        actor_type=actor.type.value, actor_id=actor.id, actor_name=actor.name,
        action=action, resource_type=resource_type,
        resource_id=None if resource_id is None else str(resource_id),
        department_id=department_id or actor.department_id, origin=actor.origin,
        detail=json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str),
        prev_hash="", hash="",
    )
    with _append_lock, Session(database.engine) as session:
        if session.get_bind().dialect.name == "postgresql":
            # Vale también si algún día hay varios procesos escribiendo
            session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PG_LOCK_KEY})
        last = session.exec(select(AuditEntry.hash).order_by(AuditEntry.id.desc()).limit(1)).first()
        entry.prev_hash = last or GENESIS
        entry.hash = _hash(entry)
        session.add(entry)
        session.commit()


def search(
    session: Session, *, department_id: str | None, all_departments: bool,
    actor: str | None = None, actor_type: str | None = None, action: str | None = None,
    resource_type: str | None = None, resource_id: str | None = None,
    since: datetime | None = None, until: datetime | None = None,
    before_id: int | None = None, limit: int = 50,
) -> list[AuditEntry]:
    """Las más recientes primero. El alcance se aplica en la consulta, no después."""
    query = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit)
    if not all_departments:
        if department_id is None:
            return []
        query = query.where(AuditEntry.department_id == department_id)
    if actor:
        query = query.where(
            (AuditEntry.actor_id == actor) | AuditEntry.actor_name.icontains(actor, autoescape=True)
        )
    for column, value in (
        (AuditEntry.actor_type, actor_type), (AuditEntry.action, action),
        (AuditEntry.resource_type, resource_type), (AuditEntry.resource_id, resource_id),
    ):
        if value:
            query = query.where(column == value)
    if since:
        query = query.where(AuditEntry.created_at >= since)
    if until:
        query = query.where(AuditEntry.created_at < until)
    if before_id:
        query = query.where(AuditEntry.id < before_id)
    return list(session.exec(query))


def verify_chain(session: Session) -> dict:
    """Recalcula toda la cadena. `broken_at` es la primera entrada que no cuadra.

    No detecta que se borren las ÚLTIMAS entradas: no queda ninguna posterior que las eche en
    falta. Para eso devuelve `last_hash`, que se puede apuntar fuera y comparar después.
    """
    previous, checked = GENESIS, 0
    for entry in session.exec(select(AuditEntry).order_by(AuditEntry.id).execution_options(yield_per=500)):
        if entry.prev_hash != previous or entry.hash != _hash(entry):
            return {"valid": False, "checked": checked, "broken_at": entry.id, "last_hash": previous}
        previous, checked = entry.hash, checked + 1
    return {"valid": True, "checked": checked, "broken_at": None, "last_hash": previous}
