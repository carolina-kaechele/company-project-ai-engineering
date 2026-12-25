"""Portal de candidatos: registro, sesión, perfil y LinkedIn.

El login federado NO crea cuentas. LinkedIn se vincula desde el perfil, con la sesión ya
iniciada, y solo después sirve para entrar. El personal de Nexova no usa nada de esto.
"""
import secrets
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.access_catalog import CANDIDATES_DEPARTMENT, Capability
from app.auditing import Auditor, get_auditor
from app.auth_models import Email, Password, Token, UserCreate
from app.config import settings
from app.deps import get_current_candidate, limit_origin, origin_of
from app.errors import ApiError
from app.permissions import require_in
from app.security import create_access_token
from app.services import audit, federated, linkedin
from app.services.login import password_login
from app.services.profiles import get_profile_by_user_id
from app.services.rate_limit import oauth_limiter, signup_limiter
from app.services.users import (
    CANDIDATE,
    EmailAlreadyExistsError,
    create_user,
    get_user_by_id,
    is_candidate,
    list_users,
)

router = APIRouter(prefix="/candidates", tags=["candidates"])
PROVIDER = "linkedin"

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Short = Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CandidateRegister(_Input):
    email: Email
    password: Password
    name: Name


class LinkedProvider(BaseModel):
    provider: str
    email_at_link_time: str
    linked_at: datetime


class CandidateMe(BaseModel):
    email: str
    name: str | None
    # Sin contraseña, LinkedIn no se puede desvincular: sería quedarse fuera
    has_password: bool
    linked_providers: list[LinkedProvider]


class AuthorizationStart(BaseModel):
    authorization_url: str
    # El navegador lo guarda y lo compara a la vuelta: así un enlace ajeno no le cuela otra sesión
    state: str


class OAuthCallback(_Input):
    code: Short
    state: Short
    redirect_uri: Short


# --- Cuenta ----------------------------------------------------------------------------------


@router.post(
    "/register", response_model=Token, status_code=201,
    dependencies=[Depends(limit_origin(signup_limiter))],
)
def register(data: CandidateRegister, request: Request) -> Token:
    try:
        user = create_user(UserCreate(**data.model_dump()), audience=CANDIDATE)
    except EmailAlreadyExistsError:
        raise ApiError(409, "not_created", "No se ha podido crear la cuenta con esos datos") from None
    _record(user, request, "candidate.registered")
    return Token(access_token=create_access_token(user))


@router.post("/login", response_model=Token)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()) -> Token:
    return password_login(form_data, origin_of(request), audience=CANDIDATE)


@router.get("/me", response_model=CandidateMe)
def read_me(candidate: dict = Depends(get_current_candidate)) -> CandidateMe:
    profile = get_profile_by_user_id(candidate["id"]) or {}
    return CandidateMe(
        email=candidate["email"], name=profile.get("name"),
        has_password=bool(candidate["hashed_password"]),
        linked_providers=federated.links_of(candidate["id"]),
    )


# --- Vincular: solo desde el perfil, con sesión --------------------------------------------------


@router.post("/me/linkedin/start", response_model=AuthorizationStart)
def start_link(candidate: dict = Depends(get_current_candidate)) -> AuthorizationStart:
    return _start("link", candidate["id"])


@router.post("/me/linkedin/callback", response_model=LinkedProvider)
def finish_link(
    data: OAuthCallback, request: Request, candidate: dict = Depends(get_current_candidate)
) -> dict:
    identity = _identity(data, "link", candidate["id"])
    try:
        linked = federated.link(candidate["id"], PROVIDER, identity.provider_user_id, identity.email)
    except federated.IdentityTakenError:
        raise ApiError(
            409, "already_linked", "Esa cuenta de LinkedIn ya está vinculada, o tú ya tienes otra"
        ) from None
    _record(candidate, request, "federated_link", identity.provider_user_id)
    return linked


@router.delete("/me/linkedin", status_code=204)
def unlink(request: Request, candidate: dict = Depends(get_current_candidate)) -> None:
    if not candidate["hashed_password"]:
        raise ApiError(
            409, "last_access_method",
            "LinkedIn es tu única forma de entrar. Crea antes una contraseña.",
        )
    removed = federated.unlink(candidate["id"], PROVIDER)
    if removed is None:
        raise ApiError(404, "not_linked", "No tienes LinkedIn vinculado")
    _record(candidate, request, "federated_unlink", removed["provider_user_id"])


# --- Entrar: solo si ya está vinculado ------------------------------------------------------------


@router.post(
    "/login/linkedin/start", response_model=AuthorizationStart,
    dependencies=[Depends(limit_origin(oauth_limiter))],
)
def start_login() -> AuthorizationStart:
    return _start("login", None)


@router.post(
    "/login/linkedin/callback", response_model=Token,
    dependencies=[Depends(limit_origin(oauth_limiter))],
)
def finish_login(data: OAuthCallback, request: Request) -> Token:
    identity = _identity(data, "login", None)
    linked = federated.find(PROVIDER, identity.provider_user_id)
    user = get_user_by_id(linked["user_id"]) if linked else None
    if user is None or not user["is_active"]:
        # Aquí no se crea nada: ni cuenta, ni perfil, ni vínculo
        _record(user, request, "federated_login_rejected", identity.provider_user_id)
        raise ApiError(
            403, "linkedin_not_linked",
            "Esa cuenta de LinkedIn no está vinculada a ningún candidato. Regístrate primero y "
            "vincúlala desde tu perfil.",
        )
    _record(user, request, "federated_login_success", identity.provider_user_id)
    # El mismo token que con contraseña: caduca igual y se invalida igual
    return Token(access_token=create_access_token(user))


# --- Comunes a los dos flujos -----------------------------------------------------------------------


def _start(purpose: federated.Purpose, user_id: str | None) -> AuthorizationStart:
    state = federated.new_state(purpose, user_id)
    try:
        return AuthorizationStart(authorization_url=linkedin.authorization_url(state), state=state)
    except linkedin.LinkedInNotConfigured:
        raise ApiError(503, "linkedin_unavailable", "LinkedIn no está disponible ahora mismo") from None


def _identity(data: OAuthCallback, purpose: federated.Purpose, user_id: str | None) -> linkedin.Identity:
    """Comprueba redirect_uri y state ANTES de hablar con LinkedIn."""
    if not secrets.compare_digest(data.redirect_uri.encode(), settings.OAUTH_REDIRECT_URI.encode()):
        raise ApiError(400, "invalid_redirect_uri", "La dirección de vuelta no es válida")
    if not federated.consume_state(data.state, purpose, user_id):
        raise ApiError(400, "invalid_state", "El intento ha caducado o no es válido. Vuelve a empezar.")
    try:
        return linkedin.fetch_identity(data.code)
    except linkedin.LinkedInError:
        raise ApiError(502, "linkedin_failed", "LinkedIn no ha confirmado tu identidad. Vuelve a intentarlo.") from None


def _record(user: dict | None, request: Request, event: str, provider_user_id: str | None = None) -> None:
    actor = (
        audit.Actor.user(user, origin_of(request)) if user
        else audit.Actor(audit.ActorType.USER, "unknown", "sin cuenta", origin_of(request))
    )
    detail = {"provider": PROVIDER, "provider_user_id": provider_user_id} if provider_user_id else {}
    audit.record(
        actor, event, "candidate", user["id"] if user else None,
        department_id=CANDIDATES_DEPARTMENT, **detail,
    )


# --- Selección consulta candidatos: queda registrado quién vio qué -------------------------------------


class CandidateSummary(BaseModel):
    id: str
    name: str | None


class CandidateProfile(CandidateSummary):
    email: str
    phone: str | None
    address: str | None


_talent = Depends(require_in(CANDIDATES_DEPARTMENT, Capability.READ))


@router.get("", response_model=list[CandidateSummary], dependencies=[_talent])
def list_candidates() -> list[dict]:
    """Solo nombres: para los datos de contacto hay que abrir el perfil, y eso se registra."""
    return [
        {"id": user["id"], "name": (get_profile_by_user_id(user["id"]) or {}).get("name")}
        for user in list_users(CANDIDATE)
    ]


@router.get("/{candidate_id}", response_model=CandidateProfile, dependencies=[_talent])
def read_candidate(candidate_id: str, auditor: Auditor = Depends(get_auditor)) -> dict:
    user = get_user_by_id(candidate_id)
    if user is None or not is_candidate(user):
        raise ApiError(404, "not_found", "Candidato no encontrado")
    auditor.record(
        "candidate.profile_viewed", "candidate", candidate_id, department_id=CANDIDATES_DEPARTMENT
    )
    profile = get_profile_by_user_id(candidate_id) or {}
    return {
        "id": user["id"], "email": user["email"],
        **{key: profile.get(key) for key in ("name", "phone", "address")},
    }
