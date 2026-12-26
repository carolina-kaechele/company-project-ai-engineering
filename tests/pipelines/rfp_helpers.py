"""Doble de la base de datos para el flujo de RFP."""
from pathlib import Path

from data.pipelines.rfp_intake.schemas import Status

PDFS = Path(__file__).resolve().parents[1] / "fixtures" / "rfp"


class MemoryStore:
    def __init__(self, other_clients=()):
        self.status = Status.ANALIZANDO
        self.statuses, self.sections, self.runs, self.drafts = [], [], [], []
        self.reason = self.handoff = self.metadata = self.document = None
        self._others = list(other_clients)

    def set_status(self, _ticket, status, reason=None):
        self.status, self.reason = status, reason
        self.statuses.append(status)

    def save_document(self, _ticket, readability, suspicious):
        self.document = (readability, suspicious)

    def save_metadata(self, _ticket, metadata):
        self.metadata = metadata

    def save_section(self, _ticket, section):
        self.sections.append(section)

    def save_handoff(self, _ticket, handoff):
        self.handoff = handoff

    def save_draft(self, _ticket, department, status, iteration, draft, evaluation):
        self.drafts.append((department, status, iteration, draft, evaluation))

    def other_clients(self, _ticket):
        return self._others

    def log_node(self, _ticket, run):
        self.runs.append(run)
