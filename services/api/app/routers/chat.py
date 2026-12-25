"""Router del chat de soporte.

- POST /chat/sessions: crea la conversación.
- WS /chat/ws/{session_id}: canal bidireccional. Primero autentica, después envía
  `session_snapshot` con el historial y, a partir de ahí, los eventos en directo.
"""
import asyncio
import json
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter, ValidationError
from pydantic import Field as PydanticField

from app.access_catalog import Capability
from app.chat_models import MESSAGE_MAX, ChatSession, ChatSessionCreate, ChatSessionRead
from app.config import settings
from app.deps import get_account, get_current_user, token_expiry
from app.permissions import access_of
from app.services import chat as chat_service
from app.services.rate_limit import RateLimitExceeded, llm_limiter
from app.services.pubsub import SubscriberTooSlow, Subscription, pubsub

router = APIRouter(prefix="/chat", tags=["chat"])

AUTH_TIMEOUT_SECONDS = 10.0
# Códigos de cierre propios (4000-4999): el cliente decide si reintenta
UNAUTHORIZED = 4401
NOT_FOUND = 4404
TRY_AGAIN = 1013

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MESSAGE_MAX)]


class _Data(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str


class _UserMessageData(_Data):
    text: Annotated[Text, PydanticField(min_length=1)]


class _InterruptData(_Data):
    # Vacío = solo parar, sin preguntar otra cosa
    new_input: Text = ""


class UserMessage(BaseModel):
    event: Literal["user_message"]
    data: _UserMessageData


class InterruptRequested(BaseModel):
    event: Literal["interrupt_requested"]
    data: _InterruptData


_client_event = TypeAdapter(
    Annotated[UserMessage | InterruptRequested, PydanticField(discriminator="event")]
)


def _owned_session(session_id: str, user: dict) -> ChatSession | None:
    """La sesión, si es de quien la pide o si es un admin (supervisión)."""
    chat = chat_service.get_session(session_id)
    if chat and (chat.user_id == user["id"] or access_of(user).can(Capability.ALL_DEPARTMENTS)):
        return chat
    return None


@router.post("/sessions", response_model=ChatSessionRead, status_code=201)
def create_session(body: ChatSessionCreate, current_user: dict = Depends(get_current_user)):
    chat = chat_service.create_session(current_user["id"], body.client_id)
    return ChatSessionRead(session_id=chat.session_id, **chat.model_dump(exclude={"id"}))


@router.post("/sessions/{session_id}/close", status_code=204)
def close_session(session_id: str, current_user: dict = Depends(get_current_user)) -> None:
    chat = _owned_session(session_id, current_user)
    if chat is None:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    chat_service.close_session(chat)


async def _authenticate(websocket: WebSocket) -> tuple[dict, float] | None:
    """(usuario, caducidad) con el JWT de ?token= o del primer frame
    {"event": "auth", "data": {"token": "…"}}. El backoffice usa el frame: una URL con el
    token acabaría en los logs de acceso."""
    try:
        token = websocket.query_params.get("token")
        if token is None:
            frame = await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_SECONDS)
            message = json.loads(frame)
            if message["event"] != "auth":
                return None
            token = message["data"]["token"]
        user = await run_in_threadpool(lambda: get_current_user(get_account(token)))
        return user, token_expiry(token)
    except (HTTPException, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        return None


@router.websocket("/ws/{session_id}")
async def chat_socket(websocket: WebSocket, session_id: str) -> None:
    # CORS no se aplica a los WebSocket: el origen se comprueba aquí
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in settings.CORS_ORIGINS:
        await websocket.close()  # sin accept(): el handshake se rechaza con un 403
        return
    # Se acepta antes de autenticar porque un navegador no ve el código de cierre si no
    await websocket.accept()
    try:
        authenticated = await _authenticate(websocket)
        if authenticated is None:
            await websocket.close(UNAUTHORIZED)
            return
        user, expires_at = authenticated
        chat = await run_in_threadpool(_owned_session, session_id, user)
        if chat is None:
            await websocket.close(NOT_FOUND)
            return
        await _converse(websocket, chat, user["id"], expires_at)
    except WebSocketDisconnect:
        pass  # la generación sigue: al volver, el snapshot trae lo que falte


async def _converse(
    websocket: WebSocket, chat: ChatSession, user_id: str, expires_at: float
) -> None:
    # Suscribirse antes de leer el historial, para no perder lo que ocurra entre medias
    with pubsub.subscribe(chat_service.channel(chat.session_id)) as subscription:
        event, seen = await run_in_threadpool(chat_service.snapshot, chat)
        await websocket.send_json(event)
        tasks = [
            asyncio.create_task(_send(websocket, subscription, event, seen)),
            asyncio.create_task(_receive(websocket, chat, user_id)),
        ]
        try:
            done, _ = await asyncio.wait(
                tasks, timeout=max(0.0, expires_at - time.time()), return_when=asyncio.FIRST_COMPLETED
            )
            if not done:
                await websocket.close(UNAUTHORIZED)  # el socket no vive más que su token
            for task in done:
                try:
                    task.result()
                except SubscriberTooSlow:
                    await websocket.close(TRY_AGAIN)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def _send(
    websocket: WebSocket, subscription: Subscription, snapshot: dict, seen: tuple[str, int]
) -> None:
    finished = {m["message_id"] for m in snapshot["data"]["messages"] if m["message_id"] != seen[0]}
    while True:
        event = await subscription.get()
        data = event["data"]
        # Lo que ya iba en el snapshot no se repite
        if data.get("message_id") in finished:
            continue
        if event["event"] == "token_chunk" and data["message_id"] == seen[0] and data["sequence"] <= seen[1]:
            continue
        await websocket.send_json(event)


async def _receive(websocket: WebSocket, chat: ChatSession, user_id: str) -> None:
    while True:
        try:
            message = _client_event.validate_json(await websocket.receive_text())
        except ValidationError:
            await _error(websocket, chat, "invalid_event", "El mensaje no es válido.")
            continue
        if message.data.session_id != chat.session_id:
            await _error(websocket, chat, "wrong_session", "Esta conexión es de otra conversación.")
            continue
        try:
            if isinstance(message, InterruptRequested):
                await run_in_threadpool(chat_service.interrupt, chat)
                text = message.data.new_input
            else:
                text = message.data.text
            if text:
                llm_limiter.hit(user_id)
                await run_in_threadpool(chat_service.send_message, chat, text)
        except RateLimitExceeded as limited:
            await _error(
                websocket, chat, "rate_limited",
                f"Has hecho demasiadas preguntas seguidas. Espera {limited.retry_after} s.",
            )
        except chat_service.ChatBusyError:
            await _error(websocket, chat, "busy", "Espera a que termine la respuesta o interrúmpela.")
        except chat_service.ChatClosedError:
            await _error(websocket, chat, "closed", "Esta conversación está cerrada.")


async def _error(websocket: WebSocket, chat: ChatSession, code: str, message: str) -> None:
    await websocket.send_json({
        "event": "error", "data": {"session_id": chat.session_id, "code": code, "message": message},
    })
