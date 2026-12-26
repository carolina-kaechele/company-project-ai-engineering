"""Contradicciones entre secciones (BRIEFING §7). Se buscan en los datos de cada borrador, no
interpretando el texto, y las resuelve una regla fija con su árbitro: nunca un modelo."""
from data.pipelines.rfp_intake import evaluators
from data.pipelines.rfp_intake.evaluators import MIN_CLOSE_DAYS
from data.pipelines.rfp_intake.schemas import DEPARTMENTS, Conflict, DepartmentId, Draft, Handoff

SALES_DIRECTOR = "Marcos Ibáñez"
SELECCION, CAPACITACION, SOPORTE = DepartmentId.SELECCION, DepartmentId.CAPACITACION, DepartmentId.SOPORTE


def find_conflicts(handoff: Handoff, drafts: dict[DepartmentId, Draft]) -> list[Conflict]:
    found = []
    search, training, support = (drafts.get(d) for d in (SELECCION, CAPACITACION, SOPORTE))

    if search and training and training.training_start_business_day is not None:
        close = max(search.time_to_close_business_days or 0, MIN_CLOSE_DAYS)
        start = training.training_start_business_day
        if start < close:
            found.append(Conflict(
                trigger_id="ttc-vs-training-window", arbiter=SALES_DIRECTOR,
                message=f"La formación empieza el día hábil {start} y los puestos no se cubren hasta el {close}",
                changes={CAPACITACION: (
                    f"La formación no puede empezar antes del día hábil {close}, cuando estén cubiertos los puestos. "
                    "Pon el primer día posible en training_start_business_day y dilo en el texto."
                )},
            ))

    if support and (problem := evaluators._support_sla(support)):
        found.append(Conflict(
            trigger_id="support-sla-missing", arbiter=DEPARTMENTS[SOPORTE].contact,
            message="La sección de Soporte no compromete el SLA de respuesta de 24 horas",
            changes={SOPORTE: problem},
        ))

    sections = {s.department_id: s for s in handoff.sections}
    wrong = {
        department: problem for department, draft in drafts.items()
        if (problem := evaluators._currency(draft, section=sections[department], client_hq=handoff.metadata.client_hq))
    }
    if wrong:
        found.append(Conflict(
            trigger_id="currency-mismatch", arbiter=SALES_DIRECTOR,
            message="Hay secciones en una moneda que no es la de la sede del cliente", changes=wrong,
        ))
    return found
