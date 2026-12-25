"""Endpoints de autenticación: login con JWT, datos del usuario actual y contraseñas."""
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm

from app.auth_models import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    MeOut,
    MessageOut,
    PasswordChangedOut,
    Profile,
    ResetPasswordRequest,
    Token,
    UserUpdate,
)
from app.auditing import Auditor, get_auditor, origin_of
from app.config import settings
from app.deps import get_current_user
from app.permissions import Access, get_access
from app.security import create_access_token, hash_password, verify_password
from app.services import audit
from app.services.email import send_password_reset_email
from app.services.password_reset import (
    consume_reset_token,
    create_reset_token,
    invalidate_reset_tokens,
)
from app.services.profiles import get_profile_by_user_id
from app.services.users import get_user_by_email, get_user_by_id, update_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Si el email no existe se verifica contra este hash igualmente, para que el tiempo
# de respuesta no delate qué emails están registrados
_DUMMY_HASH = hash_password("nexova-dummy-password")

FORGOT_PASSWORD_MESSAGE = "Si esa dirección está registrada, recibirás un enlace en breve"
INVALID_RESET_TOKEN = "El enlace no es válido o ha caducado. Solicita uno nuevo."


@router.post("/login", response_model=Token)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    """El campo username del formulario es el email (compatible con Authorize de /docs)."""
    user = get_user_by_email(form_data.username)
    password_ok = verify_password(
        form_data.password,
        user["hashed_password"] if user else _DUMMY_HASH,
    )
    if user is None or not password_ok or not user["is_active"]:
        # El email que no existe no se guarda: a veces ahí se escribe la contraseña por error
        actor = (
            audit.Actor.user(user, origin_of(request)) if user
            else audit.Actor(audit.ActorType.USER, "unknown", "email desconocido", origin_of(request))
        )
        audit.record(actor, "auth.login_failed", "session")
        # Mensaje genérico: no revela si el email existe
        raise HTTPException(
            status_code=401,
            detail="Email o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    audit.record(audit.Actor.user(user, origin_of(request)), "auth.login_succeeded", "session")
    return Token(access_token=create_access_token(user))


@router.get("/me", response_model=MeOut)
def read_me(access: Access = Depends(get_access)):
    profile = get_profile_by_user_id(access.user["id"])
    return MeOut(
        email=access.user["email"],
        role=access.role["code"] or "",
        role_id=access.role["id"] or "",
        department=access.department,
        capabilities=access.capabilities,
        profile=Profile(**profile) if profile else None,
    )


def _start_password_reset(email: str) -> None:
    """Genera el token y envía el enlace. Se ejecuta después de responder."""
    user = get_user_by_email(email)
    if user is None or not user["is_active"]:
        return
    try:
        token = create_reset_token(user["id"])
        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
        send_password_reset_email(user["email"], reset_url)
    except Exception:
        # Solo el user_id: el token en claro y el enlace no deben quedar escritos
        logger.exception(
            "No se pudo generar o enviar el enlace de recuperación al usuario %s", user["id"]
        )


@router.post("/forgot-password", response_model=MessageOut)
def forgot_password(data: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    """Siempre 200 con el mismo mensaje. Todo el trabajo va en segundo plano, así que
    ni la respuesta ni su tiempo delatan si el email está registrado."""
    background_tasks.add_task(_start_password_reset, data.email)
    return MessageOut(message=FORGOT_PASSWORD_MESSAGE)


@router.post("/reset-password", response_model=MessageOut)
def reset_password(data: ResetPasswordRequest, request: Request):
    """400 si el token no existe, ha caducado o ya se usó, o si el usuario ya no está activo.
    El token se marca como usado después de cambiar la contraseña, no antes."""

    def apply_new_password(user_id: str) -> bool:
        user = get_user_by_id(user_id)
        if user is None or not user["is_active"]:
            return False
        updated = update_user(user["id"], UserUpdate(password=data.new_password)) is not None
        if updated:
            audit.record(
                audit.Actor.user(user, origin_of(request)), "auth.password_reset", "user", user["id"]
            )
        return updated

    if not consume_reset_token(data.token, apply_new_password):
        raise HTTPException(status_code=400, detail=INVALID_RESET_TOKEN)
    return MessageOut(message="Contraseña actualizada. Ya puedes iniciar sesión.")


@router.post("/change-password", response_model=PasswordChangedOut)
def change_password(
    data: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
    auditor: Auditor = Depends(get_auditor),
):
    """400 si la contraseña actual no es correcta (no 401: la sesión sigue siendo válida).

    Cierra las demás sesiones: todos los tokens anteriores dejan de valer. Quien la cambia
    recibe uno nuevo y sigue dentro."""
    if not verify_password(data.current_password, current_user["hashed_password"]):
        raise HTTPException(status_code=400, detail="La contraseña actual no es correcta")
    user = update_user(current_user["id"], UserUpdate(password=data.new_password))
    auditor.record("auth.password_changed", "user", current_user["id"])
    # Un enlace de recuperación pedido antes ya no debe poder cambiarla
    invalidate_reset_tokens(current_user["id"])
    return PasswordChangedOut(
        message="Contraseña cambiada correctamente.", access_token=create_access_token(user)
    )
