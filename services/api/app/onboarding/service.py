"""Lo que rodea al agente: guardar, ponerlo a trabajar en segundo plano, vigilar plazos y avisar."""
import logging
import sqlite3
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from threading import Event, Lock, Thread

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app import database
from app.access_catalog import Capability, Department, department_id
from app.onboarding import material, questions
from app.onboarding.catalog import (
    CONTENT,
    ORDER,
    POSITIONS,
    REQUIRED_FOR_ACCESS,
    STAGES,
    SYSTEMS,
    Stage,
    WaitingFor,
    due_at,
)
from app.onboarding.graph import access_missing, build_graph
from app.onboarding_models import (
    AccessRequest,
    MyOnboarding,
    NoticeRead,
    Onboarding,
    OnboardingDetail,
    OnboardingEvent,
    OnboardingNotice,
    OnboardingQuestion,
    OnboardingSummary,
    QuestionRead,
    SectionRead,
    StageRead,
)
from app.permissions import access_of
from app.services import audit, email
from app.services.users import get_user_by_id, list_users

logger = logging.getLogger(__name__)
HR = department_id(Department.HUMAN_RESOURCES)
AGENT = audit.Actor.process("agente-incorporaciones", "onboarding")
REMIND_BEFORE = timedelta(hours=24)
_SWEEP_SECONDS = 600


class AccessDenied(Exception):
    """Se ha intentado pedir accesos antes de tiempo. `missing`: qué etapas faltan."""

    def __init__(self, missing: list[Stage]):
        super().__init__("Faltan etapas")
        self.missing = missing


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=value.tzinfo or UTC)


# --- Las herramientas del agente -----------------------------------------------------------------


class AgentTools:
    """graph.Tools, atadas a una incorporación. Todo queda en el registro como el agente."""

    def __init__(self, onboarding_id: int):
        self._id = onboarding_id

    def _update(self, change) -> Onboarding:
        with Session(database.engine, expire_on_commit=False) as session:
            row = session.get_one(Onboarding, self._id)
            change(row)
            session.add(row)
            session.commit()
            return row

    def _audit(self, action: str, **detail) -> None:
        audit.record(AGENT, action, "onboarding", self._id, department_id=HR, **detail)

    def show(self, stage: Stage, waiting_for: WaitingFor, attempt: int, review: list[str], comment: str | None) -> None:
        def change(row: Onboarding) -> None:
            row.stage, row.waiting_for, row.attempt = stage.value, waiting_for.value, attempt
            row.review, row.comment = review, comment

        self._update(change)
        self._audit("onboarding.stage_opened", stage=stage.value, waiting_for=waiting_for.value, attempt=attempt)

    def complete(self, stage: Stage) -> None:
        def change(row: Onboarding) -> None:
            row.completed = {**row.completed, stage.value: datetime.now(UTC).isoformat()}

        self._update(change)
        self._audit("onboarding.stage_completed", stage=stage.value)

    def finish(self) -> None:
        def change(row: Onboarding) -> None:
            row.stage, row.closed_at = Stage.DONE.value, datetime.now(UTC)

        self._update(change)
        self._audit("onboarding.finished")

    def warn_manager(self, stage: Stage, attempt: int) -> None:
        with Session(database.engine) as session:
            row = session.get_one(Onboarding, self._id)
            notify(session, row, f"check_failed:{stage.value}:{attempt}", WaitingFor.MANAGER,
                   f"{row.hire_name} no ha superado «{STAGES[stage].name}» en dos intentos. Quizá necesite tu ayuda.")

    def request_access(self) -> None:
        request_access(self._id, AGENT)

    def answer(self, question_id: int) -> None:
        with Session(database.engine) as session:
            asked = session.get_one(OnboardingQuestion, question_id)
            row = session.get_one(Onboarding, self._id)
            if asked.status != "pending":
                return
            found = questions.answer(asked.question, row.position)
            if found:
                asked.status, asked.answer, asked.source = "answered", found.text, found.source
            else:
                asked.status = "escalated"
            session.add(asked)
            session.commit()
            if not found:
                # Sin copiar la duda: el aviso puede salir por email
                notify(session, row, f"question:{question_id}", WaitingFor.PEOPLE_LEAD,
                       f"{row.hire_name} tiene una duda que no está en el material oficial.")
        self._audit(f"onboarding.question_{'answered' if found else 'escalated'}", question_id=question_id)


def request_access(onboarding_id: int, actor: audit.Actor) -> list[str]:
    """La única puerta para pedir accesos, la llame quien la llame. AccessDenied si falta algo."""
    with Session(database.engine) as session:
        row = session.get_one(Onboarding, onboarding_id)
        if missing := access_missing(list(row.completed)):
            audit.record(actor, "onboarding.access_denied", "onboarding", onboarding_id, department_id=HR,
                         missing=[m.value for m in missing])
            raise AccessDenied(missing)
        existing = set(session.exec(select(AccessRequest.system).where(AccessRequest.onboarding_id == onboarding_id)))
        systems = list(SYSTEMS[POSITIONS[row.position][1]])
        new = [system for system in systems if system not in existing]
        session.add_all(AccessRequest(onboarding_id=onboarding_id, system=system) for system in new)
        session.commit()
    if new:
        audit.record(actor, "onboarding.access_requested", "onboarding", onboarding_id, department_id=HR, systems=new)
    return systems


# --- El agente trabajando -----------------------------------------------------------------------

_jobs = ThreadPoolExecutor(max_workers=4, thread_name_prefix="onboarding")
# Una incorporación, de una en una; varias, a la vez
_locks: dict[int, Lock] = defaultdict(Lock)


@lru_cache(maxsize=1)
def _graph():
    database.DATA_DIR.mkdir(parents=True, exist_ok=True)
    saver = SqliteSaver(sqlite3.connect(database.DATA_DIR / "onboarding-checkpoints.sqlite", check_same_thread=False))
    return build_graph(saver)


def _config(onboarding_id: int) -> dict:
    return {"configurable": {"thread_id": f"onboarding-{onboarding_id}", "tools": AgentTools(onboarding_id)}}


def _send(session: Session, onboarding_id: int, **payload) -> None:
    """Guarda lo que ha llegado y despierta al agente. Confirma la sesión."""
    session.add(OnboardingEvent(onboarding_id=onboarding_id, payload=payload))
    session.commit()
    _jobs.submit(work, onboarding_id)


def work(onboarding_id: int) -> None:
    """Le da al agente todo lo pendiente, por orden."""
    with _locks[onboarding_id]:
        try:
            while event := _next_event(onboarding_id):
                _advance(onboarding_id, event)
                with Session(database.engine) as session:
                    stored = session.get_one(OnboardingEvent, event["id"])
                    stored.handled = True
                    session.add(stored)
                    session.commit()
        except Exception:
            # Sigue pendiente: la próxima ronda lo vuelve a intentar desde el último checkpoint
            logger.exception("Incorporación %s: el agente se ha parado", onboarding_id)


def _next_event(onboarding_id: int) -> dict | None:
    with Session(database.engine) as session:
        found = session.exec(
            select(OnboardingEvent).where(OnboardingEvent.onboarding_id == onboarding_id, col(OnboardingEvent.handled).is_(False))
            .order_by(col(OnboardingEvent.id)).limit(1)
        ).first()
        return {"id": found.id, **found.payload} if found else None


def _advance(onboarding_id: int, event: dict) -> None:
    graph, config = _graph(), _config(onboarding_id)
    if event["kind"] == "start":
        if graph.get_state(config).values:
            graph.invoke(None, config)
        else:
            graph.invoke({"position": event["position"], "completed": []}, config)
        return
    state = graph.get_state(config)
    if state.next and not state.interrupts:
        graph.invoke(None, config)  # se paró a mitad de un paso: lo acaba antes de seguir
        state = graph.get_state(config)
    if state.next and state.values.get("event", {}).get("id") != event["id"]:
        graph.invoke(Command(resume=event), config)


# --- Plazos y avisos -----------------------------------------------------------------------------


def _emails(row: Onboarding, recipient: WaitingFor) -> list[str]:
    if recipient is WaitingFor.PEOPLE_LEAD:
        return [user["email"] for user in list_users() if user.get("is_active") and leads_people(user)]
    user = get_user_by_id(row.hire_user_id if recipient is WaitingFor.HIRE else row.manager_user_id)
    return [user["email"]] if user else []


def notify(session: Session, row: Onboarding, key: str, recipient: WaitingFor, message: str) -> bool:
    """Avisa una sola vez por `key`: en la aplicación y por email."""
    try:
        with session.begin_nested():
            session.add(OnboardingNotice(onboarding_id=row.id, key=key, recipient=recipient.value, message=message))
    except IntegrityError:
        return False
    session.commit()
    audit.record(AGENT, "onboarding.notified", "onboarding", row.id, department_id=HR,
                 kind=key.split(":")[0], recipient=recipient.value)
    for address in _emails(row, recipient):
        try:
            email.send_notice(address, "Tu incorporación" if recipient is WaitingFor.HIRE else "Incorporaciones", message)
        except Exception as error:  # el aviso ya está en la aplicación
            logger.warning("No se ha podido enviar un aviso de incorporación (%s)", type(error).__name__)
    return True


def check_deadlines(now: datetime | None = None) -> None:
    """Recuerda 24 horas antes del plazo y escala cuando se pasa."""
    now = now or datetime.now(UTC)
    with Session(database.engine, expire_on_commit=False) as session:
        for row in session.exec(select(Onboarding).where(col(Onboarding.closed_at).is_(None))).all():
            stage = Stage(row.stage)
            due, name = due_at(stage, row.start_date, row.office), STAGES[stage].name
            if now >= due:
                message = f"La etapa «{name}» de {row.hire_name} ha superado su plazo."
                notify(session, row, f"overdue:{stage.value}", WaitingFor.MANAGER, message)
                if stage is Stage.NDA:  # sin ella no hay accesos
                    notify(session, row, f"overdue_people:{stage.value}", WaitingFor.PEOPLE_LEAD, message)
            elif now >= due - REMIND_BEFORE:
                notify(session, row, f"reminder:{stage.value}", WaitingFor.HIRE,
                       f"La etapa «{name}» termina el {due:%d/%m a las %H:%M}.")


def resume_pending() -> None:
    with Session(database.engine) as session:
        waiting = session.exec(
            select(OnboardingEvent.onboarding_id).where(col(OnboardingEvent.handled).is_(False)).distinct()
        ).all()
    for onboarding_id in waiting:
        _jobs.submit(work, onboarding_id)


def start_monitor() -> Event:
    """Al arrancar la API y cada diez minutos: lo que quedó a medias y los plazos."""
    stop = Event()

    def loop() -> None:
        while True:
            try:
                resume_pending()
                check_deadlines()
            except Exception:
                logger.exception("No se han podido revisar las incorporaciones")
            if stop.wait(_SWEEP_SECONDS):
                return

    Thread(target=loop, name="onboarding-monitor", daemon=True).start()
    return stop


# --- Lo que hacen las personas ---------------------------------------------------------------------


def leads_people(user: dict) -> bool:
    """Patricia Solís: supervisora de RR. HH. Un administrador de otro departamento no."""
    access = access_of(user)
    return access.department_id == HR and access.can(Capability.UPDATE)


def manages(user: dict, row: Onboarding) -> bool:
    """El responsable directo, y solo si sigue siéndolo de ese departamento."""
    access = access_of(user)
    return (
        user["id"] == row.manager_user_id
        and access.can(Capability.UPDATE)
        and access.department_id == department_id(POSITIONS[row.position][1])
    )


def may_decide(user: dict, row: Onboarding) -> bool:
    if user["id"] == row.hire_user_id:
        return False
    if row.waiting_for == WaitingFor.MANAGER:
        return manages(user, row)
    return row.waiting_for == WaitingFor.PEOPLE_LEAD and leads_people(user)


def create(session: Session, hire: dict, manager: dict, data) -> Onboarding:
    row = Onboarding(
        hire_user_id=hire["id"], hire_name=data.name, manager_user_id=manager["id"], manager_name=data.manager_name,
        position=data.position, office=data.office.value, start_date=data.start_date,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    _send(session, row.id, kind="start", position=row.position)
    return row


def send_paperwork(session: Session, row: Onboarding) -> None:
    _send(session, row.id, kind="paperwork", stage=row.stage)


def send_answers(session: Session, row: Onboarding, answers: dict[str, str]) -> None:
    _send(session, row.id, kind="answers", stage=row.stage, attempt=row.attempt, answers=answers)


def send_decision(session: Session, row: Onboarding, action: str, comment: str | None) -> None:
    _send(session, row.id, kind="decision", stage=row.stage, action=action, comment=comment)


def ask(session: Session, row: Onboarding, question: str) -> OnboardingQuestion:
    asked = OnboardingQuestion(onboarding_id=row.id, question=question)
    session.add(asked)
    session.commit()
    session.refresh(asked)
    _send(session, row.id, kind="question", stage=row.stage, question_id=asked.id)
    return asked


# --- Consulta ------------------------------------------------------------------------------------


def is_running(session: Session, onboarding_id: int) -> bool:
    return session.exec(select(OnboardingEvent.id).where(
        OnboardingEvent.onboarding_id == onboarding_id, col(OnboardingEvent.handled).is_(False)
    ).limit(1)).first() is not None


def summary(session: Session, row: Onboarding) -> OnboardingSummary:
    stage, open_ = Stage(row.stage), row.closed_at is None
    due = due_at(stage, row.start_date, row.office) if open_ else None
    label, department = POSITIONS[row.position]
    return OnboardingSummary(
        id=row.id, name=row.hire_name, position=label, department_id=department_id(department), office=row.office,
        manager_name=row.manager_name, start_date=row.start_date, stage=stage,
        stage_name=STAGES[stage].name if open_ else "Terminada", waiting_for=row.waiting_for if open_ else None,
        due_at=due, overdue=open_ and datetime.now(UTC) >= due, running=is_running(session, row.id),
        closed_at=row.closed_at and _utc(row.closed_at),
    )


def detail(session: Session, row: Onboarding, user: dict, recipients: tuple[WaitingFor, ...]) -> OnboardingDetail:
    def rows(model):
        return session.exec(select(model).where(model.onboarding_id == row.id).order_by(col(model.id))).all()

    return OnboardingDetail(
        **summary(session, row).model_dump(),
        stages=[
            StageRead(stage=s, name=STAGES[s].name, due_at=due_at(s, row.start_date, row.office),
                      completed_at=row.completed.get(s.value))
            for s in ORDER
        ],
        comment=row.comment,
        notices=[
            NoticeRead(recipient=n.recipient, message=n.message, created_at=_utc(n.created_at))
            for n in rows(OnboardingNotice) if n.recipient in recipients
        ],
        questions=[
            QuestionRead(**{**q.model_dump(), "created_at": _utc(q.created_at)}) for q in rows(OnboardingQuestion)
        ],
        access_requests=[a.system for a in rows(AccessRequest)],
        access_missing=[STAGES[s].name for s in REQUIRED_FOR_ACCESS if s.value not in row.completed],
        can_decide=may_decide(user, row),
    )


def mine(session: Session, row: Onboarding, user: dict) -> MyOnboarding:
    stage = Stage(row.stage)
    studying = stage in CONTENT and row.waiting_for == WaitingFor.HIRE
    sections = material.content(stage, row.position)[1] if studying else []
    return MyOnboarding(
        **detail(session, row, user, (WaitingFor.HIRE,)).model_dump(),
        attempt=row.attempt,
        review=[SectionRead(title=s.title, text=s.text) for s in sections if s.title in row.review],
        content=[SectionRead(title=s.title, text=s.text) for s in sections],
        check=material.questions(stage, row.position, row.attempt) if studying else [],
    )
