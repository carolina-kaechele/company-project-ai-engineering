"""El recorrido de una incorporación: un agente, un grafo de etapas y un hilo por persona.

Cada etapa son dos nodos. El primero la abre y el segundo se para (`interrupt`) hasta que llega algo:
un trámite marcado, unas respuestas, una decisión o una duda. El hilo es `onboarding-{id}` y sus
checkpoints están en disco: puede pasar una semana, o un reinicio, entre dos pasos.

El agente solo puede hacer lo que hay en `Tools`. En el estado no va ningún dato personal.
"""
from typing import Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from app.onboarding import material
from app.onboarding.catalog import (
    CONTENT,
    FAILURES_BEFORE_NOTICE,
    ORDER,
    REQUIRED_FOR_ACCESS,
    Stage,
    WaitingFor,
)


class Tools(Protocol):
    """Todo lo que el agente puede hacer, siempre sobre su incorporación. No puede aprobar,
    marcar trámites, leer otras incorporaciones, ni ver ni tocar usuarios."""

    def show(self, stage: Stage, waiting_for: WaitingFor, attempt: int, review: list[str], comment: str | None) -> None: ...
    def complete(self, stage: Stage) -> None: ...
    def finish(self) -> None: ...
    def warn_manager(self, stage: Stage, attempt: int) -> None: ...
    def request_access(self) -> None: ...
    def answer(self, question_id: int) -> None: ...


class State(TypedDict, total=False):
    position: str
    stage: str
    completed: list[str]
    # Comprobaciones hechas en esta etapa. No vuelve a cero si el responsable la rechaza
    attempt: int
    failures: int
    review: list[str]
    comment: str | None
    # Lo último que ha llegado: {id, kind, stage, attempt, …}
    event: dict
    outcome: str


def _tools(config: RunnableConfig) -> Tools:
    return config["configurable"]["tools"]


def _receive(state: State, expected: str) -> State:
    """La pausa. Lo que no toca en este punto no cambia nada, y se sigue esperando."""
    event = interrupt({"stage": state["stage"], "expects": expected})
    if event["kind"] == "question":
        return {"event": event, "outcome": "question"}
    fits = event["kind"] == expected and event["stage"] == state["stage"]
    return {"event": event, "outcome": "accepted" if fits else "ignored"}


def _open(stage: Stage, waiting_for: WaitingFor):
    def node(state: State, config: RunnableConfig) -> State:
        new = state.get("stage") != stage
        fresh = {"attempt": 0, "failures": 0, "review": [], "comment": None} if new else {}
        now = {**state, **fresh}
        if stage is Stage.CLOSING and new:
            _tools(config).request_access()
        _tools(config).show(stage, waiting_for, now["attempt"], now["review"], now["comment"])
        return {"stage": stage.value, **fresh}

    return node


def _done(state: State, stage: Stage, config: RunnableConfig) -> State:
    _tools(config).complete(stage)
    return {"completed": [*state.get("completed", []), stage.value], "outcome": "next"}


def _wait_paperwork(stage: Stage):
    def node(state: State, config: RunnableConfig) -> State:
        received = _receive(state, "paperwork")
        if received["outcome"] != "accepted":
            return received
        return {**received, **_done(state, stage, config)}

    return node


def _wait_check(stage: Stage):
    def node(state: State, config: RunnableConfig) -> State:
        received = _receive(state, "answers")
        event = received["event"]
        if received["outcome"] == "accepted" and event["attempt"] != state["attempt"]:
            received["outcome"] = "ignored"  # respuestas de una comprobación anterior
        if received["outcome"] != "accepted":
            return received
        passed, review = material.grade(stage, state["position"], state["attempt"], event["answers"])
        if not passed:
            failures = state["failures"] + 1
            if failures == FAILURES_BEFORE_NOTICE:
                _tools(config).warn_manager(stage, state["attempt"])
            return {**received, "outcome": "retry", "attempt": state["attempt"] + 1, "failures": failures, "review": review}
        if stage is Stage.ROLE:  # falta su responsable
            return {**received, "outcome": "next", "review": [], "comment": None}
        return {**received, **_done(state, stage, config)}

    return node


def role_approval(state: State, config: RunnableConfig) -> State:
    _tools(config).show(Stage.ROLE, WaitingFor.MANAGER, state["attempt"], [], None)
    return {}


def _wait_decision(stage: Stage):
    def node(state: State, config: RunnableConfig) -> State:
        received = _receive(state, "decision")
        if received["outcome"] != "accepted":
            return received
        if received["event"]["action"] == "approve":
            return {**received, **_done(state, stage, config)}
        # Otra comprobación, con preguntas distintas, y el comentario a la vista
        return {
            **received, "outcome": "rejected", "attempt": state["attempt"] + 1, "failures": 0,
            "review": [], "comment": received["event"]["comment"],
        }

    return node


def answer_question(state: State, config: RunnableConfig) -> State:
    _tools(config).answer(state["event"]["question_id"])
    return {}


def finish(_state: State, config: RunnableConfig) -> State:
    _tools(config).finish()
    return {"stage": Stage.DONE.value}


def access_missing(completed: list[str]) -> list[Stage]:
    return [stage for stage in REQUIRED_FOR_ACCESS if stage.value not in completed]


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    builder = StateGraph(State)
    waits: dict[str, dict[str, str]] = {}  # nodo que espera → a dónde va según lo que pase

    for i, stage in enumerate(ORDER):
        after = ORDER[i + 1].value if i + 1 < len(ORDER) else "finish"
        opened, wait = stage.value, f"{stage.value}_wait"
        if stage in CONTENT:
            builder.add_node(opened, _open(stage, WaitingFor.HIRE))
            builder.add_node(wait, _wait_check(stage))
            waits[wait] = {"next": "role_approval" if stage is Stage.ROLE else after, "retry": opened}
        elif stage is Stage.CLOSING:
            builder.add_node(opened, _open(stage, WaitingFor.PEOPLE_LEAD))
            builder.add_node(wait, _wait_decision(stage))
            waits[wait] = {"next": after, "rejected": opened}
        else:
            builder.add_node(opened, _open(stage, WaitingFor.HR))
            builder.add_node(wait, _wait_paperwork(stage))
            waits[wait] = {"next": after}
        builder.add_edge(opened, wait)

    builder.add_node(role_approval)
    builder.add_node("role_approval_wait", _wait_decision(Stage.ROLE))
    builder.add_edge("role_approval", "role_approval_wait")
    # Rechazada: vuelve al principio de la etapa
    waits["role_approval_wait"] = {"next": Stage.WAYS_OF_WORKING.value, "rejected": Stage.ROLE.value}

    # Una duda se contesta desde cualquier pausa, y se vuelve a la misma
    for wait, routes in waits.items():
        answer = f"{wait}_question"
        builder.add_node(answer, answer_question)
        builder.add_edge(answer, wait)
        builder.add_conditional_edges(wait, lambda s: s["outcome"], {**routes, "ignored": wait, "question": answer})

    builder.add_node(finish)
    builder.add_edge(START, Stage.WELCOME.value)
    builder.add_edge("finish", END)
    return builder.compile(checkpointer=checkpointer, name="onboarding")
