"""Lo que el flujo necesita de fuera. La API lo implementa sobre PostgreSQL
(services/api/app/services/rfp_store.py) y los tests, en memoria: el flujo no sabe de BD ni de HTTP."""
import functools
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from langgraph.errors import GraphInterrupt

from data.pipelines.rfp_intake.schemas import (
    ApprovalStatus,
    Conflict,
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


class Store(Protocol):
    def set_status(self, ticket_id: str, status: Status, reason: str | None = None) -> None: ...
    def save_document(self, ticket_id: str, readability: dict, suspicious: bool) -> None: ...
    def save_metadata(self, ticket_id: str, metadata: Metadata) -> None: ...
    def save_section(self, ticket_id: str, section: Section) -> None: ...
    def save_handoff(self, ticket_id: str, handoff: Handoff) -> None: ...
    # Parte 2
    def save_draft(
        self, ticket_id: str, department_id: DepartmentId, status: SectionStatus, iteration: int,
        draft: Draft, evaluation: EvaluationResult | None,
    ) -> None: ...
    def other_clients(self, ticket_id: str) -> list[str]: ...
    # Parte 3
    def load_handoff(self, ticket_id: str) -> Handoff: ...
    def load_sections(self, ticket_id: str) -> list[SectionRecord]: ...
    def set_approval(
        self, ticket_id: str, department_id: DepartmentId, status: ApprovalStatus,
        approver: str | None = None, message: str | None = None,
    ) -> None: ...
    def save_conflicts(self, ticket_id: str, conflicts: list[Conflict]) -> None: ...
    def save_final_document(self, ticket_id: str, document: FinalDocument) -> None: ...
    def log_node(self, ticket_id: str, run: dict[str, Any]) -> None: ...


@dataclass
class Runtime:
    store: Store
    # Dice si un texto intenta dar órdenes al sistema (app.agent.guardrails.find_injection)
    find_injection: Callable[[str], str | None] = lambda _text: None


def runtime(config: RunnableConfig) -> Runtime:
    return config["configurable"]["runtime"]


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return value


def traced(agent: str, *reads: str):
    """Registra cada ejecución del nodo: agente, entrada, salida, hora y error."""
    def decorate(node):
        @functools.wraps(node)
        def run(state: dict, config: RunnableConfig):
            started, clock = datetime.now(UTC), time.perf_counter()
            entry = {
                "agent": agent, "started_at": started,
                "input": _plain({key: state.get(key) for key in reads}), "output": None, "error": None,
            }
            try:
                output = node(state, config)
                entry["output"] = _plain(output)
                return output
            except GraphInterrupt:
                entry["output"] = {"waiting_for_human": True}  # no es un fallo: es la pausa
                raise
            except Exception as error:
                entry["error"] = type(error).__name__
                raise
            finally:
                entry["duration_ms"] = round((time.perf_counter() - clock) * 1000)
                runtime(config).store.log_node(state["ticket_id"], entry)
        return run
    return decorate
