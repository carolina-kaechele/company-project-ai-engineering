"""Entrada con email y contraseña, para el personal y para los candidatos."""
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm

from app.auth_models import Token
from app.deps import too_many_requests
from app.security import create_access_token, hash_password, verify_password
from app.services import audit
from app.services.rate_limit import login_limiter
from app.services.users import audience_of, get_user_by_email

# Si no hay contraseña que comprobar se verifica contra este hash igualmente, para que el
# tiempo de respuesta no delate qué emails están registrados
_DUMMY_HASH = hash_password("nexova-dummy-password")


def password_login(form_data: OAuth2PasswordRequestForm, origin: str, audience: str) -> Token:
    """401 genérico en todos los fallos. Una cuenta de candidato no entra en el backoffice, ni
    al revés, y el mensaje tampoco lo dice.

    429 al sexto fallo seguido. Se cuenta antes de comprobar, para que tampoco pasen muchos
    intentos a la vez, y se devuelve si la contraseña era buena."""
    with too_many_requests():
        login_limiter.check(origin, form_data.username)
    user = get_user_by_email(form_data.username)
    hashed = user["hashed_password"] if user else None
    password_ok = verify_password(form_data.password, hashed or _DUMMY_HASH) and bool(hashed)
    if user is None or not password_ok or not user["is_active"] or audience_of(user) != audience:
        # El email que no existe no se guarda: a veces ahí se escribe la contraseña por error
        actor = (
            audit.Actor.user(user, origin) if user
            else audit.Actor(audit.ActorType.USER, "unknown", "email desconocido", origin)
        )
        audit.record(actor, "auth.login_failed", "session")
        raise HTTPException(
            status_code=401,
            detail="Email o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    login_limiter.forgive(origin, form_data.username)
    audit.record(audit.Actor.user(user, origin), "auth.login_succeeded", "session")
    return Token(access_token=create_access_token(user))
