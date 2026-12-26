"""Doble de la base de datos para el flujo de RFP."""
from pathlib import Path

from data.pipelines.rfp_intake.schemas import SectionRecord, Status

PDFS = Path(__file__).resolve().parents[1] / "fixtures" / "rfp"


class MemoryStore:
    def __init__(self, other_clients=()):
        self.status = Status.ANALIZANDO
        self.statuses, self.sections, self.runs, self.drafts = [], [], [], []
        self.reason = self.handoff = self.metadata = self.document = None
        self._others = list(other_clients)
        self.records: dict = {}
        self.approvals: list = []
        self.conflicts: list = []
        self.final = None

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
        if evaluation is not None:
            old = self.records.get(department)
            self.records[department] = SectionRecord(
                department_id=department, draft=draft, evaluation=evaluation,
                approval_status=old and old.approval_status, approver=old and old.approver,
            )

    def load_handoff(self, _ticket):
        return self.handoff

    def load_sections(self, _ticket):
        return [self.records[s.department_id] for s in self.handoff.sections]

    def set_approval(self, _ticket, department, status, approver=None, message=None):
        self.records[department] = self.records[department].model_copy(update={"approval_status": status, "approver": approver})
        self.approvals.append((department.value, status.value, message))

    def save_conflicts(self, _ticket, conflicts):
        self.conflicts.append([c.trigger_id for c in conflicts])

    def save_final_document(self, _ticket, document):
        self.final = document

    def other_clients(self, _ticket):
        return self._others

    def log_node(self, _ticket, run):
        self.runs.append(run)
