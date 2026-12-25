"""Hash de contraseñas (bcrypt) y emisión de tokens JWT."""
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.hash import bcrypt  # libpass: fork mantenido y compatible de passlib

from app.config import settings


def hash_password(plain: str) -> str:
    return bcrypt.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Devuelve False también si el hash está corrupto o la contraseña supera 72 bytes."""
    try:
        return bcrypt.verify(plain, hashed)
    except ValueError:
        return False


def create_access_token(
    user: dict, *, minutes: int | None = None, scope: str | None = None, client_id: str | None = None
) -> str:
    """`ver` ata el token a la contraseña actual: al cambiarla, los anteriores dejan de valer.

    Con `scope` es un token delegado: solo abre las rutas de ese scope (services/oauth.py)."""
    lifetime = timedelta(minutes=minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    claims = {
        "sub": user["id"], "exp": datetime.now(timezone.utc) + lifetime, "ver": user.get("token_version", 0)
    }
    if scope is not None:
        claims |= {"scope": scope, "client_id": client_id}
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Claims de un token válido, o JWTError (también si ha caducado).

    Durante una rotación vale también la firma de SECRET_KEY_PREVIOUS."""
    # require_exp: python-jose acepta por defecto un token sin "exp", que no caducaría nunca
    options = {"require_exp": True}
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM], options=options)
    except JWTError:
        if settings.SECRET_KEY_PREVIOUS is None:
            raise
        return jwt.decode(
            token, settings.SECRET_KEY_PREVIOUS, algorithms=[settings.ALGORITHM], options=options
        )
