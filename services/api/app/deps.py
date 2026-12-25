"""Dependencias de autenticación y autorización para los routers."""
from collections.abc import Callable
from contextlib import contextmanager

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from app.security import decode_access_token
from app.services.rate_limit import RateLimitExceeded, RateLimiter, llm_limiter, write_limiter
from app.services.users import get_user_by_id, is_candidate

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_account(token: str = Depends(oauth2_scheme), request: Request = None) -> dict:
    """La cuenta del token, sea de personal o de un candidato. Cualquier fallo es un 401 sin
    más detalle. Las rutas usan get_current_user o get_current_candidate."""
    credentials_error = HTTPException(
        status_code=401,
        detail="No se han podido validar las credenciales",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
    except JWTError:
        raise credentials_error from None

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise credentials_error

    user = get_user_by_id(user_id)
    if user is None or not user.get("is_active"):
        raise credentials_error
    if payload.get("ver", 0) != user.get("token_version", 0):
        # Emitido antes de cambiar la contraseña
        raise credentials_error

    if (scope := payload.get("scope")) is not None:
        # Token delegado: lo usa el servidor MCP en nombre de esta persona
        from app.services.oauth import scope_allows

        if request is None or not scope_allows(scope, request.method, request.url.path):
            raise HTTPException(status_code=403, detail="Este token no permite esta operación")
        user["via"] = payload["client_id"]
    return user


def get_current_user(account: dict = Depends(get_account)) -> dict:
    """El personal de Nexova. Un candidato recibe 403 en todo el backoffice."""
    if is_candidate(account):
        raise HTTPException(status_code=403, detail="Esta cuenta es del portal de candidatos")
    return account


def get_current_candidate(account: dict = Depends(get_account)) -> dict:
    if not is_candidate(account):
        raise HTTPException(status_code=403, detail="Solo para cuentas de candidatos")
    return account


def token_expiry(token: str) -> float:
    """`exp` de un token que get_current_user ya ha validado (segundos epoch)."""
    return float(jwt.get_unverified_claims(token)["exp"])


@contextmanager
def too_many_requests(message: str = "Demasiados intentos. Espera un momento y vuelve a probar."):
    """Un límite superado sale como 429, con Retry-After en segundos."""
    try:
        yield
    except RateLimitExceeded as error:
        raise HTTPException(
            status_code=429, detail=message, headers={"Retry-After": str(error.retry_after)}
        ) from None


def origin_of(request: Request) -> str:
    """La IP de la conexión. X-Forwarded-For lo escribe quien llama: solo uvicorn decide si
    fiarse de él (--forwarded-allow-ips)."""
    return request.client.host if request.client else "desconocido"


def limit_origin(limiter: RateLimiter) -> Callable[[Request], None]:
    """Dependencia para los endpoints sin sesión: un límite por origen."""

    def dependency(request: Request) -> None:
        with too_many_requests():
            limiter.hit(origin_of(request))

    return dependency


def limit_llm(current_user: dict = Depends(get_current_user)) -> dict:
    """Para los endpoints que llaman a un modelo: 429 si el usuario supera el límite."""
    with too_many_requests("Has hecho demasiadas preguntas seguidas. Espera un momento."):
        llm_limiter.hit(current_user["id"])
    return current_user


def limit_writes(request: Request, current_user: dict = Depends(get_current_user)) -> None:
    """Para los routers del backoffice: límite por usuario en todo lo que no sea leer."""
    if request.method not in ("GET", "HEAD"):
        with too_many_requests("Has hecho demasiados cambios seguidos. Espera un momento."):
            write_limiter.hit(current_user["id"])


def require_confirmation(confirm: bool = False) -> None:
    """Para las acciones que no se pueden deshacer: exige ?confirm=true, que el cliente solo
    debe enviar después de que una persona lo haya confirmado."""
    if not confirm:
        raise HTTPException(
            status_code=409, detail="Esta acción no se puede deshacer. Confírmala para continuar."
        )
