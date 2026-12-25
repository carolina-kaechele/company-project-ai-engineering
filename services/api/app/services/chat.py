"""Chat de soporte: turnos del agente, interrupciones e historial.

El productor (el agente, en un hilo) publica eventos en el canal `chat.<session_id>`. No
conoce las conexiones: cero, una o varias pueden estar suscritas a la misma generación.
"""
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Lock, RLock

from sqlmodel import Session, select

from app import database
from app.agent.nodes import GenerationAborted
from app.agent.runner import AgentRunError, run_agent
from app.chat_models import (
    ChatMessage,
    ChatMessageRead,
    ChatSession,
    MessageRole,
    MessageStatus,
    SessionStatus,
)
from app.permissions import access_of
from app.services.pubsub import pubsub
from app.services.users import get_user_by_id

logger = logging.getLogger(__name__)

FAILED_TEXT = "No he podido responder ahora mismo. Inténtalo de nuevo en unos minutos."

_producers = ThreadPoolExecutor(max_workers=16, thread_name_prefix="chat-agent")


class ChatBusyError(Exception):
    """Ya hay una respuesta en curso: hay que interrumpirla para enviar otro mensaje."""


class ChatClosedError(Exception):
    """La sesión está cerrada."""


@dataclass
class Turn:
    """Una respuesta en curso. `lock` ordena tokens e interrupción: tras cerrar el turno no
    se publica ni un token más, aunque el modelo tarde en enterarse."""
    message_pk: int
    message_id: str
    text: str = ""
    sequence: int = 0
    closed: bool = False
    lock: RLock = field(default_factory=RLock)


_turns: dict[int, Turn] = {}
_turns_lock = Lock()


def channel(session_id: str) -> str:
    return f"chat.{session_id}"


def _publish(session_id: str, event: str, **data) -> None:
    pubsub.publish(channel(session_id), {"event": event, "data": {"session_id": session_id, **data}})


# --- Sesiones ------------------------------------------------------------------------


def create_session(user_id: str, client_id: str) -> ChatSession:
    with Session(database.engine, expire_on_commit=False) as db:
        chat = ChatSession(user_id=user_id, client_id=client_id)
        db.add(chat)
        db.commit()
        return chat


def get_session(session_id: str) -> ChatSession | None:
    number = session_id.removeprefix("chat_")
    if not (session_id.startswith("chat_") and number.isascii() and number.isdigit() and len(number) < 10):
        return None
    with Session(database.engine) as db:
        return db.get(ChatSession, int(number))


def close_session(chat: ChatSession) -> None:
    interrupt(chat)
    _set_session_status(chat, SessionStatus.CLOSED)


def _set_session_status(chat: ChatSession, status: SessionStatus) -> None:
    with Session(database.engine) as db:
        stored = db.get(ChatSession, chat.id)
        stored.status = status.value
        db.add(stored)
        db.commit()


# --- Historial -------------------------------------------------------------------------


def snapshot(chat: ChatSession) -> tuple[dict, tuple[str, int]]:
    """(evento session_snapshot, (message_id, sequence) hasta donde llega).

    Incluye la respuesta en curso con lo generado hasta ahora. Quien ya esté suscrito tiene
    que descartar los tokens de ese mensaje con sequence menor o igual: ya van en el texto.
    """
    turn = _turns.get(chat.id)
    with turn.lock if turn else Lock():
        live = turn if turn and not turn.closed else None
        with Session(database.engine) as db:
            rows = db.exec(
                select(ChatMessage).where(ChatMessage.chat_id == chat.id).order_by(ChatMessage.id)
            ).all()
            status = db.get(ChatSession, chat.id).status
        messages = []
        for row in rows:
            text, state = row.text, row.status
            if live and row.id == live.message_pk:
                text = live.text
            elif state == MessageStatus.STREAMING:
                state = MessageStatus.INTERRUPTED  # la API se reinició a media respuesta
            messages.append(ChatMessageRead(
                message_id=row.message_id, role=row.role, text=text, status=state
            ).model_dump())
        seen = (live.message_id, live.sequence) if live else ("", 0)
    event = {"event": "session_snapshot", "data": {
        "session_id": chat.session_id, "status": status, "messages": messages,
    }}
    return event, seen


# --- Turnos ------------------------------------------------------------------------------


def send_message(chat: ChatSession, text: str) -> None:
    """Guarda el mensaje del usuario y arranca un turno nuevo del asistente."""
    with _turns_lock:
        current = _turns.get(chat.id)
        if current and not current.closed:
            raise ChatBusyError
        with Session(database.engine) as db:
            stored = db.get(ChatSession, chat.id)
            if stored.status == SessionStatus.CLOSED:
                raise ChatClosedError
            stored.status = SessionStatus.ACTIVE.value
            question = ChatMessage(chat_id=chat.id, role=MessageRole.USER.value, text=text)
            db.add_all([stored, question])
            db.flush()
            answer = ChatMessage(
                chat_id=chat.id, role=MessageRole.ASSISTANT.value, status=MessageStatus.STREAMING.value
            )
            db.add(answer)
            db.commit()
            turn = Turn(message_pk=answer.id, message_id=answer.message_id)
            question_id = question.message_id
        _turns[chat.id] = turn
    _publish(chat.session_id, "user_message", message_id=question_id, text=text)
    _producers.submit(_produce, chat, turn, text)


def interrupt(chat: ChatSession) -> bool:
    """Aborta la respuesta en curso. Lo ya escrito se conserva, marcado como interrumpido."""
    turn = _turns.get(chat.id)
    if turn is None or not _finish(chat, turn, MessageStatus.INTERRUPTED):
        return False
    _set_session_status(chat, SessionStatus.INTERRUPTED)
    return True


def _scope(chat: ChatSession) -> Callable[[str], bool]:
    """El alcance del dueño del chat ahora mismo, no el que tenía al abrirlo."""
    user = get_user_by_id(chat.user_id)
    return access_of(user).sees if user else lambda _department_id: False


def _produce(chat: ChatSession, turn: Turn, question: str) -> None:
    def on_token(token: str) -> None:
        with turn.lock:
            if turn.closed:
                return
            turn.text += token
            turn.sequence += 1
            _publish(
                chat.session_id, "token_chunk",
                message_id=turn.message_id, token=token, sequence=turn.sequence,
            )

    try:
        run_agent(
            question, user_id=chat.user_id, thread_id=chat.session_id,
            on_token=on_token, cancelled=lambda: turn.closed, sees=_scope(chat),
        )
        _finish(chat, turn, MessageStatus.COMPLETED)
    except GenerationAborted:
        pass  # interrupt() ya cerró el turno
    except AgentRunError:
        _finish(chat, turn, MessageStatus.FAILED)
    except Exception:
        logger.exception("Chat %s: fallo inesperado del productor", chat.session_id)
        _finish(chat, turn, MessageStatus.FAILED)


_FINAL_EVENTS = {
    MessageStatus.COMPLETED: "generation_completed",
    MessageStatus.INTERRUPTED: "generation_interrupted",
    MessageStatus.FAILED: "generation_failed",
}


def _finish(chat: ChatSession, turn: Turn, status: MessageStatus) -> bool:
    """Cierra el turno una sola vez: si coinciden fin e interrupción, gana la primera."""
    with turn.lock:
        if turn.closed:
            return False
        if status is MessageStatus.FAILED and not turn.text:
            turn.text = FAILED_TEXT
        with Session(database.engine) as db:
            message = db.get(ChatMessage, turn.message_pk)
            message.text = turn.text
            message.status = status.value
            db.add(message)
            db.commit()
        turn.closed = True
        extra = {} if status is MessageStatus.COMPLETED else {"status": status.value}
        if status is MessageStatus.FAILED:
            extra["text"] = turn.text
        _publish(chat.session_id, _FINAL_EVENTS[status], message_id=turn.message_id, **extra)
    with _turns_lock:
        if _turns.get(chat.id) is turn:
            del _turns[chat.id]
    return True
