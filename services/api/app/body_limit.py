"""Límite de tamaño de las peticiones, antes de cargarlas en memoria.

FastAPI lee el cuerpo entero antes de validarlo y de comprobar la sesión: sin un tope, un
desconocido puede agotar la memoria con una sola petición.
"""
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MB = 1024 * 1024
DEFAULT_LIMIT = 1 * MB
# El CSV de incidencias (50 MB) más lo que añade el formulario
LIMITS = {"/api/incidents/analyze": 51 * MB, "/rfp/uploads": 11 * MB}


class _TooLarge(Exception):
    pass


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        limit = LIMITS.get(scope["path"], DEFAULT_LIMIT)
        too_large = JSONResponse({"detail": "La petición es demasiado grande"}, status_code=413)
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if not declared.isdigit() or int(declared) > limit:
            return await too_large(scope, receive, send)

        # Sin Content-Length, o si miente, se cuenta lo que va llegando
        received = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                exceeded = True
                raise _TooLarge
            return message

        async def guarded_send(message: Message) -> None:
            # Quien leía el cuerpo convierte el corte en un 400 o un 500: se cambia por el 413
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _TooLarge:
            pass
        if exceeded:
            await too_large(scope, receive, send)
