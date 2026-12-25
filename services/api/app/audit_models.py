"""Registro de auditoría: tabla `audit_log` de Supabase. Solo se añade, nunca se cambia.

Tres barreras, de dentro afuera:
1. Un trigger en la base de datos rechaza UPDATE, DELETE y TRUNCATE, los lance quien los lance.
2. Cada entrada lleva el hash de la anterior: si alguien quita el trigger y toca una fila,
   la cadena deja de cuadrar (services/audit.py, verify_chain).
3. La aplicación no tiene ninguna función que modifique o borre.
"""
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, DateTime, Text, event
from sqlalchemy.schema import DDL
from sqlmodel import Field, SQLModel


class ActorType(StrEnum):
    USER = "user"
    PROCESS = "process"


class AuditEntry(SQLModel, table=True):
    __tablename__ = "audit_log"
    __table_args__ = (CheckConstraint("actor_type IN ('user', 'process')", name="ck_audit_actor_type"),)

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    actor_type: str = Field(max_length=10)
    # id del usuario en TinyDB o nombre del proceso. "unknown" en un login con un email que no existe
    actor_id: str = Field(max_length=100, index=True)
    # Nombre legible en ese momento: el usuario puede cambiar o borrarse después
    actor_name: str = Field(max_length=320)
    action: str = Field(max_length=60, index=True)
    resource_type: str = Field(max_length=40, index=True)
    resource_id: str | None = Field(default=None, max_length=100, index=True)
    # A quién le compete la entrada: es lo que ve un supervisor
    department_id: str | None = Field(default=None, max_length=60, index=True)
    # IP de la petición o identificador del proceso
    origin: str = Field(max_length=100)
    # JSON con lo que cambió. Nunca contraseñas ni contenido de mensajes
    detail: str = Field(default="{}", sa_column=Column(Text, nullable=False))
    prev_hash: str = Field(max_length=64)
    hash: str = Field(max_length=64)


_table = AuditEntry.__table__
_MESSAGE = "audit_log es de solo escritura: no se puede modificar ni borrar"

event.listen(_table, "after_create", DDL(f"""
CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '{_MESSAGE}'; END;
$$ LANGUAGE plpgsql
""").execute_if(dialect="postgresql"))
event.listen(_table, "after_create", DDL("""
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()
""").execute_if(dialect="postgresql"))
event.listen(_table, "after_create", DDL("""
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()
""").execute_if(dialect="postgresql"))
for _operation in ("UPDATE", "DELETE"):
    event.listen(_table, "after_create", DDL(f"""
CREATE TRIGGER audit_log_no_{_operation.lower()} BEFORE {_operation} ON audit_log
BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END
""").execute_if(dialect="sqlite"))
