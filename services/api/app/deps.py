"""Dependencias de autenticación y autorización para los routers."""
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from app.config import settings
from app.services.rate_limit import RateLimitExceeded, llm_limiter
from app.services.users import get_user_by_id, is_candidate

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_account(token: str = Depends(oauth2_scheme)) -> dict:
    """La cuenta del token, sea de personal o de un candidato. Cualquier fallo es un 401 sin
    más detalle. Las rutas usan get_current_user o get_current_candidate."""
    credentials_error = HTTPException(
        status_code=401,
        detail="No se han podido validar las credenciales",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        # JWTError incluye ExpiredSignatureError (token caducado).
        # require_exp: python-jose acepta por defecto un token sin "exp", que no caducaría nunca
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require_exp": True},
        )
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


def limit_llm(current_user: dict = Depends(get_current_user)) -> dict:
    """Para los endpoints que llaman a un modelo: 429 si el usuario supera el límite."""
    try:
        llm_limiter.hit(current_user["id"])
    except RateLimitExceeded as error:
        raise HTTPException(
            status_code=429,
            detail="Has hecho demasiadas preguntas seguidas. Espera un momento.",
            headers={"Retry-After": str(error.retry_after)},
        ) from None
    return current_user


def require_confirmation(confirm: bool = False) -> None:
    """Para las acciones que no se pueden deshacer: exige ?confirm=true, que el cliente solo
    debe enviar después de que una persona lo haya confirmado."""
    if not confirm:
        raise HTTPException(
            status_code=409, detail="Esta acción no se puede deshacer. Confírmala para continuar."
        )
