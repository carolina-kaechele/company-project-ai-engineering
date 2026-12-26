"""RFP, Parte 3: pausa y reanudación, ramas independientes, límites, arbitraje y documento final."""
import sqlite3

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from rfp_helpers import PDFS, MemoryStore

from data.eval import offline_rfp
from data.eval.offline_backend import offline
from data.pipelines.rfp_intake import approval, drafting, intake
from data.pipelines.rfp_intake.conflicts import find_conflicts
from data.pipelines.rfp_intake.runtime import Runtime
from data.pipelines.rfp_intake.schemas import Draft, Handoff, Section, Status

A, B = "seleccion", "capacitacion"


class Flow:
    """La Parte 3 como la mueve la API, con aprobaciones simuladas."""

    def __init__(self, database, ticket_id="tkt_0001"):
        self.ticket_id, self.store = ticket_id, MemoryStore()
        saver = SqliteSaver(sqlite3.connect(database, check_same_thread=False))
        self.reviews, self.closing = approval.build_review_graph(saver), approval.build_closing_graph(saver)

    def _config(self, thread=None):
        return {"configurable": {"runtime": Runtime(store=self.store), **({"thread_id": thread} if thread else {})}}

    def upload(self, number):
        """Partes 1 y 2 completas, desde el PDF del BRIEFING."""
        pdf = (PDFS / f"nexova-request-{number}.pdf").read_bytes()
        intake.get_intake_graph().invoke({"ticket_id": self.ticket_id, "pdf": pdf}, self._config())
        drafting.get_drafting_graph().invoke({"ticket_id": self.ticket_id, "handoff": self.store.handoff}, self._config())
        return self

    def close(self):
        self.closing.invoke({"ticket_id": self.ticket_id}, self._config(approval.closing_thread(self.ticket_id)))

    def open(self, *departments):
        for department in departments:
            self.reviews.invoke({"ticket_id": self.ticket_id, "department_id": department}, self._review(department))

    def _review(self, department):
        return self._config(approval.review_thread(self.ticket_id, department))

    def decide(self, department, action="approve", **extra):
        decision = {"action": action, "approver": f"{department}@nexova.example", **extra}
        self.reviews.invoke(Command(resume=decision), self._review(department))

    def waiting(self, department) -> bool:
        return self.reviews.get_state(self._review(department)).next == ("wait_for_human",)

    def approval(self, department):
        return self.store.records[department].approval_status

    def runs(self, agent):
        return [r for r in self.store.runs if r["agent"] == agent]


@pytest.fixture(autouse=True)
def model():
    with offline():
        yield


@pytest.fixture
def database(tmp_path):
    return str(tmp_path / "checkpoints.sqlite")


@pytest.fixture
def flow(database):
    return Flow(database).upload(1)


# --- De punta a punta --------------------------------------------------------------------------


def test_e2e_del_pdf_al_documento_final_con_aprobaciones_simuladas(flow):
    flow.close()
    flow.open(A, B)
    flow.decide(A)
    flow.close()
    assert flow.store.final is None  # falta un departamento
    flow.decide(B, comment="Correcto")
    flow.close()

    final = flow.store.final
    assert flow.store.status is Status.TERMINADO
    assert final.markdown.startswith("# Propuesta para Vantex Retail Group, S.A.")
    assert [(s["department_id"], s["approver"]) for s in final.sections] == [(A, f"{A}@nexova.example"), (B, f"{B}@nexova.example")]
    assert final.currency == "EUR"
    assert all(s["content"] in final.markdown for s in final.sections)
    # Trazabilidad: agente, entrada, salida y hora en cada paso, desde el PDF hasta el documento
    agents = [r["agent"] for r in flow.store.runs]
    assert agents[0] == "converter" and agents[-1] == "document_synthesizer"
    assert all(r["started_at"] and r["input"] is not None and r["output"] is not None for r in flow.store.runs)


# --- Pausa y reanudación -----------------------------------------------------------------------------


def test_aprobar_b_mientras_a_sigue_interrumpido(flow):
    flow.open(A, B)
    assert flow.waiting(A) and flow.waiting(B)
    flow.decide(B)
    assert flow.approval(B) == "approved" and not flow.waiting(B)
    assert flow.approval(A) == "pending" and flow.waiting(A)
    flow.decide(A)
    assert flow.approval(A) == "approved"


def test_se_reanuda_donde_estaba_tambien_tras_reiniciar(flow, database):
    flow.open(A)
    before = len(flow.store.runs)

    again = Flow(database)  # otro proceso: los checkpoints están en disco
    again.store = flow.store
    assert again.waiting(A)
    again.decide(A)
    assert [r["agent"] for r in flow.store.runs[before:]] == ["human_reviewer", "approval_recorder"]
    assert len(flow.runs("converter")) == len(flow.runs("generator_seleccion")) == 1


def test_dos_tickets_no_comparten_checkpoint(database):
    first, second = Flow(database, "tkt_0001").upload(1), Flow(database, "tkt_0002").upload(1)
    first.open(A), second.open(A)
    first.decide(A)
    assert first.approval(A) == "approved" and second.waiting(A)
    assert approval.review_thread("tkt_0001", A) == "rfp-tkt_0001:seleccion"


@pytest.mark.parametrize("bad", [
    {"action": "aprobar", "approver": "x"}, {"action": "approve"}, {"action": "reject", "approver": "x"},
    {"action": "approve", "approver": "x", "otra": 1}, "sí",
])
def test_una_respuesta_no_valida_no_entra_y_se_vuelve_a_preguntar(flow, bad):
    flow.open(A)
    flow.reviews.invoke(Command(resume=bad), flow._review(A))
    assert flow.waiting(A) and flow.approval(A) == "pending"
    assert flow.store.approvals[-1][2] == "La respuesta no era válida"


# --- Cambios, rechazo y límites ---------------------------------------------------------------------------


def test_pedir_cambios_vuelve_al_generador_de_ese_departamento_y_se_vuelve_a_preguntar(flow):
    flow.open(A, B)
    flow.decide(A, "request_changes", comment="Explica mejor la terna")
    assert flow.waiting(A) and flow.approval(A) == "pending"
    [_, second] = flow.runs("generator_seleccion")
    assert len(flow.runs("generator_capacitacion")) == 1
    assert flow.store.status is Status.EN_EVALUACION  # corregir no mueve el ticket hacia atrás
    flow.decide(A)
    assert flow.approval(A) == "approved"


def test_a_la_cuarta_peticion_de_cambios_hay_que_corregir_a_mano(flow):
    flow.open(A)
    for _ in range(approval.MAX_REVIEW_ROUNDS + 1):
        flow.decide(A, "request_changes", comment="Otra vez")
    assert len(flow.runs("change_requester")) == approval.MAX_REVIEW_ROUNDS
    assert "corrige el texto a mano" in flow.store.approvals[-1][2]
    edited = "Cubrimos los 5 puestos en 30 días hábiles. Garantía de satisfacción a 90 días."
    flow.decide(A, edited_content=edited)
    assert (flow.approval(A), flow.store.records[A].draft.content) == ("approved", edited)


def test_rechazar_para_la_propuesta_y_no_genera_documento(flow):
    flow.open(A, B)
    flow.decide(A, "reject", comment="No tenemos equipo")
    flow.decide(B)
    flow.close()
    assert flow.approval(A) == "rejected"
    assert flow.store.final is None


def test_si_el_modelo_falla_al_corregir_no_se_pierde_nada(flow, monkeypatch):
    flow.open(A)
    before = flow.store.records[A].draft
    monkeypatch.setattr(offline_rfp, "_draft", lambda *_: (_ for _ in ()).throw(ConnectionError()))
    flow.decide(A, "request_changes", comment="Cambia algo")
    assert flow.waiting(A) and flow.store.records[A].draft == before
    assert "modelo no ha respondido" in flow.store.approvals[-1][2]


# --- Conflictos y árbitro (BRIEFING §7) ------------------------------------------------------------------------


def handoff(*departments, hq="Spain"):
    return Handoff(
        ticket_id="t", summary="s", open_questions=[], metadata={"client_hq": hq},
        sections=[Section(department_id=d, contact="x", analysis={"key_aspects": []}) for d in departments],
    )


SLA = "SLA de respuesta de 24 horas"


@pytest.mark.parametrize(("expected", "hq", "drafts"), [
    ([], "Spain", {A: {"time_to_close_business_days": 30}, B: {"training_start_business_day": 30}}),
    ([("ttc-vs-training-window", "Marcos Ibáñez", [B])], "Spain", {A: {"time_to_close_business_days": 30}, B: {"training_start_business_day": 10}}),
    # Aunque Selección prometa 5 días, lo realista son 15
    ([("ttc-vs-training-window", "Marcos Ibáñez", [B])], "Spain", {A: {"time_to_close_business_days": 5}, B: {"training_start_business_day": 10}}),
    ([], "Spain", {A: {"time_to_close_business_days": 30}, B: {}}),  # formación para otras personas
    ([("support-sla-missing", "Roberto Díaz", ["soporte"])], "Spain", {"soporte": {}}),
    ([], "Spain", {"soporte": {"content": SLA, "response_sla_hours": 24}}),
    ([("currency-mismatch", "Marcos Ibáñez", [B])], "Spain", {A: {"time_to_close_business_days": 30}, B: {"currency": "USD"}}),
])
def test_los_conflictos_salen_de_los_datos_y_cada_uno_tiene_su_arbitro(expected, hq, drafts):
    built = {d: Draft(**{"content": "Texto", "currency": "EUR", **fields}) for d, fields in drafts.items()}
    found = find_conflicts(handoff(*drafts, hq=hq), built)
    assert [(c.trigger_id, c.arbiter, list(c.changes)) for c in found] == expected


@pytest.fixture
def early_training(monkeypatch):
    """Capacitación quiere empezar el día 10; Selección no acaba hasta el 30."""
    text, _ = offline_rfp._DRAFTS[B]
    monkeypatch.setitem(offline_rfp._DRAFTS, B, (text, {"training_start_business_day": 10}))


def test_el_arbitro_obliga_a_retrasar_la_formacion_antes_de_preguntar_a_nadie(early_training, database):
    flow = Flow(database).upload(1)
    flow.close()
    assert flow.store.conflicts == [["ttc-vs-training-window"], []]
    assert flow.store.records[B].draft.training_start_business_day == 30
    assert len(flow.runs("arbiter")) == 1 and len(flow.runs("generator_seleccion")) == 1


def test_un_arbitraje_anula_la_firma_de_lo_que_cambia(early_training, database):
    flow = Flow(database).upload(1)
    flow.open(A, B)
    flow.decide(A), flow.decide(B)
    flow.close()
    assert flow.approval(A) == "approved" and flow.approval(B) == "pending"
    assert flow.store.approvals[-1][2].startswith("Marcos Ibáñez: La formación empieza el día hábil 10")
    assert flow.store.final is None


def test_el_arbitraje_tiene_limite(early_training, database, monkeypatch):
    flow = Flow(database).upload(1)
    original = offline_rfp._draft
    monkeypatch.setattr(offline_rfp, "_draft", lambda d, t: {**original(d, t), **({"training_start_business_day": 10} if d == B else {})})
    flow.close()
    rewrites = len(flow.runs("generator_capacitacion")) - 1
    assert rewrites == approval.MAX_ARBITRATIONS
    assert flow.store.conflicts[-1] == ["ttc-vs-training-window"]  # queda abierto, a la vista
    assert flow.store.final is None

    # Agotado el límite, lo arregla una persona: corrige el texto y el plazo
    flow.open(A, B)
    flow.decide(A), flow.decide(B)
    flow.close()
    assert flow.store.final is None and flow.approval(B) == "pending"
    flow.open(B)
    flow.decide(B, edited_content="Empezamos el día 30. Garantía de satisfacción a 90 días.", training_start_business_day=30)
    flow.close()
    assert flow.store.status is Status.TERMINADO


@pytest.mark.parametrize(("change", "message"), [({"response_sla_hours": None}, "SLA"), ({"currency": "EUR"}, "USD")])
def test_soporte_no_se_puede_aprobar_sin_sla_ni_en_otra_moneda(database, monkeypatch, change, message):
    original = offline_rfp._draft
    monkeypatch.setattr(offline_rfp, "_draft", lambda d, t: {**original(d, t), **change})
    flow = Flow(database).upload(2)
    flow.open("soporte")
    flow.decide("soporte")
    assert flow.waiting("soporte") and flow.approval("soporte") == "pending"
    assert "No se puede aprobar todavía" in flow.store.approvals[-1][2] and message in flow.store.approvals[-1][2]
    flow.decide("soporte", edited_content="Un equipo de 12 agentes. SLA de respuesta de 24 horas. Garantía de satisfacción a 90 días.")
    assert flow.approval("soporte") == "approved"
