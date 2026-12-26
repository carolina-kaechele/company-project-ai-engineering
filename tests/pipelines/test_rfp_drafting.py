"""RFP, Parte 2: generadores, evaluadores, ciclo de corrección y su límite."""
import json
import threading

import pytest
from rfp_helpers import PDFS, MemoryStore

from data.eval.offline_backend import offline
from data.pipelines import rag
from data.pipelines.rfp_intake import drafting, evaluators, intake
from data.pipelines.rfp_intake.runtime import Runtime
from data.pipelines.rfp_intake.schemas import Draft, Handoff, Section, SectionStatus, Status

GOOD = (
    "Ponemos en marcha un equipo de 12 agentes para su marca. Trabajan en turnos, todos los días. "
    "Respondemos con un SLA de respuesta de 24 horas. Tiene la garantía de satisfacción de Nexova a 90 días."
)
SUPPORT = {"content": GOOD, "currency": "USD", "response_sla_hours": 24, "agents": 12}


def section(department="soporte", aspect="Piden 12 agentes las 24 horas", evidence="12 support agents covering us 24/7"):
    return Section(department_id=department, contact="X", analysis={"key_aspects": [{"aspect": aspect, "evidence": evidence}]})


def handoff(*sections, hq="Miami"):
    return Handoff(
        ticket_id="tkt_0001", metadata={"client_name": "NubeSoft", "client_hq": hq, "services_requested": []},
        summary="Resumen", sections=list(sections) or [section()], open_questions=[],
    )


@pytest.fixture
def store():
    return MemoryStore(other_clients=["Vantex Retail Group"])


@pytest.fixture
def model(monkeypatch):
    """Borradores en cola por departamento; la pertinencia pasa salvo que se diga otra cosa."""
    class Fake:
        drafts: dict = {}
        missing: list = []
        prompts: list = []

    fake = Fake()
    fake.drafts, fake.missing, fake.prompts = {}, [], []

    def generate(messages):
        role = messages[0]["content"].splitlines()[0].removeprefix("AGENTE: ")
        fake.prompts.append((role, messages[1]["content"]))
        if role == "evaluador de pertinencia":
            return json.dumps({"missing": fake.missing.pop(0) if fake.missing else []})
        queue = fake.drafts[role.removeprefix("redactor de ")]
        return json.dumps(queue.pop(0) if len(queue) > 1 else queue[0])

    monkeypatch.setattr(rag, "_generate", generate)
    monkeypatch.setattr(rag, "retrieve", lambda q: [{"section": "Tarifas", "text": "Entre 1.800 y 2.400 USD por agente"}])
    return fake


def run(store, work=None, **extra):
    return drafting.get_drafting_graph().invoke(
        {"ticket_id": "tkt_0001", "handoff": work or handoff(), **extra},
        {"configurable": {"runtime": Runtime(store=store)}},
    )["drafted"]


# --- Generador y ciclo -----------------------------------------------------------------------------


def test_un_borrador_bueno_pasa_a_la_primera(store, model):
    model.drafts["soporte"] = [SUPPORT]
    [done] = run(store)
    assert (done.status, done.iterations) == (SectionStatus.PASSED, 1)
    assert done.evaluation.overall_pass and done.evaluation.feedback_for_generator == ""
    assert set(done.evaluation.dump()) == {
        "department_id", "readability", "relevance", "compliance", "overall_pass", "feedback_for_generator",
    }
    assert set(done.evaluation.dump()["compliance"]) == {"pass", "rule_ids", "violations"}


def test_si_falla_vuelve_al_generador_con_lo_que_tiene_que_corregir(store, model):
    model.drafts["soporte"] = [{**SUPPORT, "content": GOOD.replace("Respondemos con un SLA de respuesta de 24 horas. ", "")}, SUPPORT]
    model.missing = [[1], []]
    [done] = run(store)
    assert (done.status, done.iterations) == (SectionStatus.PASSED, 2)
    second = [text for role, text in model.prompts if role == "redactor de soporte"][1]
    correction = second.split("CORRIGE ESTO:")[1]
    assert "SLA de respuesta de 24 horas" in correction and "Falta tratar esto: Piden 12 agentes" in correction


def test_a_la_tercera_se_queda_el_borrador_para_una_persona(store, model):
    model.drafts["soporte"] = [{**SUPPORT, "currency": "EUR"}]
    [done] = run(store)
    assert (done.status, done.iterations) == (SectionStatus.NEEDS_HUMAN_REVIEW, drafting.MAX_ITERATIONS)
    assert done.draft.content == GOOD
    assert [v.rule_id for v in done.evaluation.compliance.violations] == ["currency-by-hq"]
    assert sum(role == "redactor de soporte" for role, _ in model.prompts) == 3


def test_un_departamento_atascado_no_frena_a_otro(store, model):
    model.drafts["soporte"] = [{**SUPPORT, "currency": "EUR"}]
    model.drafts["capacitacion"] = [{"content": "Un programa para su equipo. Tiene la garantía de Nexova a 90 días.", "currency": "USD"}]
    done = {d.department_id: d.status for d in run(store, handoff(section(), section("capacitacion", "Formación", "Formación")))}
    assert done == {"soporte": "needs_human_review", "capacitacion": "passed"}


def test_los_tres_evaluadores_corren_a_la_vez(store, model, monkeypatch):
    model.drafts["soporte"] = [SUPPORT]
    together = threading.Barrier(3, timeout=5)
    for name in ("readability", "relevance", "compliance"):
        original = getattr(evaluators, name)
        monkeypatch.setattr(evaluators, name, lambda *a, original=original, **k: together.wait() is not None and original(*a, **k))
    run(store)


def test_sin_base_de_conocimiento_se_redacta_igual(store, model, monkeypatch):
    monkeypatch.setattr(rag, "retrieve", lambda q: (_ for _ in ()).throw(ConnectionError("qdrant")))
    model.drafts["soporte"] = [SUPPORT]
    assert run(store)[0].status is SectionStatus.PASSED


def test_se_puede_redactar_solo_un_departamento(store, model):
    model.drafts["soporte"] = [SUPPORT]
    work = handoff(section(), section("capacitacion", "Formación", "Formación"))
    assert [d.department_id for d in run(store, work, only=["soporte"])] == ["soporte"]


# --- Cumplimiento: una regla del BRIEFING §5 cada caso ----------------------------------------------------


def check(department="soporte", hq="Miami", known="12 agentes, 1.800 USD, 5 puestos", others=(), **draft):
    result = evaluators.compliance(
        Draft(**{**(SUPPORT if department == "soporte" else {"currency": "USD"}), **draft}), section(department), hq, known, list(others)
    )
    assert result.passed is (not result.violations)
    return [v.rule_id for v in result.violations]


WARRANTY = " Garantía de satisfacción a 90 días."


@pytest.mark.parametrize(("expected", "case"), [
    ([], {}),
    (["guarantee-90-days"], {"content": "Un SLA de 24 horas."}),
    (["currency-by-hq"], {"hq": "Spain"}),
    (["currency-by-hq"], {"content": GOOD + " Son 1.800 euros."}),
    (["currency-by-hq"], {"hq": None}),
    (["support-sla-24h"], {"content": "Respondemos pronto." + WARRANTY}),
    (["support-sla-24h"], {"response_sla_hours": 48}),
    (["anonymous-references"], {"content": GOOD + " Como hicimos con Vantex Retail Group.", "others": ["Vantex Retail Group"]}),
    (["no-invented-figures"], {"content": GOOD + " Con 37 agentes."}),
    ([], {"content": GOOD + " En total, 21.600 USD al mes."}),  # 12 × 1.800
])
def test_reglas_de_soporte_y_comunes(expected, case):
    assert check(**case) == expected


@pytest.mark.parametrize(("expected", "days", "text"), [
    ([], 30, "Cubrimos los puestos."), (["executive-search-min-15-days"], 10, "Cubrimos los puestos."),
    (["executive-search-min-15-days"], None, "Cubrimos los puestos."),
    (["executive-search-min-15-days"], 30, "El cierre será en 2 semanas."),  # el dato dice una cosa y el texto otra
])
def test_una_busqueda_ejecutiva_no_promete_menos_de_15_dias_habiles(expected, days, text):
    found = check("seleccion", content=text + WARRANTY, time_to_close_business_days=days, known="2 puestos")
    assert found == expected


# --- Legibilidad y pertinencia -------------------------------------------------------------------------------


def test_una_frase_interminable_no_pasa_y_dice_cual():
    text = "Nexova " + "se encarga de todo el trabajo con el equipo y " * 6 + "nada más."
    result = evaluators.readability(Draft(content=text))
    assert not result.passed and "Divide esta frase" in result.details


def test_la_pertinencia_solo_puede_senalar_aspectos_que_existen(model):
    model.missing = [[1, 7]]
    result = evaluators.relevance(Draft(**SUPPORT), section())
    assert (result.passed, result.missing_aspects) == (False, ["Piden 12 agentes las 24 horas"])


# --- De la Parte 1 a la Parte 2 ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("number", "departments", "currency"), [(1, {"seleccion", "capacitacion"}, "EUR"), (2, {"soporte"}, "USD")])
def test_las_rfp_del_briefing_llegan_a_borrador(number, departments, currency):
    store = MemoryStore()
    config = {"configurable": {"runtime": Runtime(store=store)}}
    with offline():
        intake.get_intake_graph().invoke({"ticket_id": "t", "pdf": (PDFS / f"nexova-request-{number}.pdf").read_bytes()}, config)
        done = run(store, store.handoff)
    assert {d.department_id for d in done} == departments
    assert all(d.status is SectionStatus.PASSED for d in done), [d.evaluation.feedback_for_generator for d in done]
    assert {d.draft.currency for d in done} == {currency}
    assert store.statuses[0] is Status.ANALISIS_COMPLETO
    assert set(store.statuses[1:]) == {Status.GENERANDO_BORRADOR, Status.EN_EVALUACION}
    if number == 2:
        assert done[0].iterations == 2  # el simulador olvida el SLA la primera vez
