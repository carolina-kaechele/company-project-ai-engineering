"""Endpoints de usuarios: alta (solo admin) y gestión protegida (propio usuario o admin)."""
from fastapi import APIRouter, Depends, HTTPException, Response

from app.access_catalog import MIN_RANK, Capability
from app.auth_models import AssignmentUpdate, UserCreate, UserOut, UserUpdate
from app.auditing import Auditor, get_auditor
from app.database import departments_table, roles_table
from app.deps import require_confirmation, too_many_requests
from app.permissions import ROLE_DENIED, Access, access_of, get_access, require
from app.services.access import get_row
from app.security import verify_password
from app.services.password_reset import invalidate_reset_tokens
from app.services.rate_limit import password_check_limiter
from app.services.users import (
    EmailAlreadyExistsError,
    assign,
    create_user,
    delete_user,
    get_user_by_id,
    is_candidate,
    list_users,
    update_user,
)

router = APIRouter(prefix="/users", tags=["users"])

# Campos que solo un admin puede modificar
ADMIN_ONLY_FIELDS = {"is_active"}
# Con cualquiera de los dos se entra en la cuenta: el email recibe los enlaces de recuperación
CREDENTIAL_FIELDS = {"email", "password"}


def _to_user_out(doc: dict) -> UserOut:
    """Convierte el documento de TinyDB en la respuesta (sin hashed_password)."""
    return UserOut(
        id=doc["id"],
        email=doc["email"],
        role_id=doc["role_id"],
        department_id=doc.get("department_id"),
        is_active=doc["is_active"],
        created_at=doc["created_at"],
    )


def _staff(user_id: str) -> dict | None:
    """Los candidatos no se administran aquí: para estas rutas no existen."""
    user = get_user_by_id(user_id)
    return None if user is None or is_candidate(user) else user


def _not_found() -> HTTPException:
    # Detail fijo: no se repite el id recibido
    return HTTPException(status_code=404, detail="Usuario no encontrado")


def _ensure_self_or_admin(user_id: str, access: Access) -> None:
    if access.user["id"] != user_id and not access.can(Capability.ADMINISTER):
        raise HTTPException(status_code=403, detail=ROLE_DENIED)


def ensure_current_password(user: dict, current_password: str | None) -> None:
    """400 si no es la contraseña actual, 429 si se está adivinando. El token no basta: puede
    ser robado."""
    with too_many_requests():
        password_check_limiter.hit(user["id"])
    if not verify_password(current_password or "", user["hashed_password"]):
        raise HTTPException(status_code=400, detail="La contraseña actual no es correcta")
    password_check_limiter.forgive(user["id"])


def _ensure_another_admin(user_id: str) -> None:
    """409 si es el último admin activo: sin ninguno, nadie podría volver a dar permisos."""
    admins = [
        user["id"] for user in list_users()
        if user["is_active"] and access_of(user).can(Capability.ADMINISTER)
    ]
    if admins == [user_id]:
        raise HTTPException(status_code=409, detail="Es el único admin activo: nombra antes a otro")


@router.post("", response_model=UserOut, status_code=201)
def register_user(
    payload: UserCreate,
    _access: Access = Depends(require(Capability.ADMINISTER)),
    auditor: Auditor = Depends(get_auditor),
):
    """Alta de una persona del equipo, solo para admin: una cuenta da acceso a datos de
    clientes, proveedores e inventario. Empieza como empleado y sin departamento:
    se asignan en PATCH /users/{id}/assignment."""
    try:
        user = create_user(payload)
    except EmailAlreadyExistsError:
        # Detail neutro: ni el email ni si ya está registrado
        raise HTTPException(
            status_code=409, detail="No se ha podido crear la cuenta con esos datos"
        ) from None
    auditor.record("user.created", "user", user["id"])
    return _to_user_out(user)


@router.get("", response_model=list[UserOut])
def read_users(_access: Access = Depends(require(Capability.ADMINISTER))):
    """Listado completo de usuarios: solo admin."""
    return [_to_user_out(doc) for doc in list_users()]


@router.get("/{user_id}", response_model=UserOut)
def read_user(user_id: str, access: Access = Depends(get_access)):
    # Permiso antes que existencia: un no-admin recibe 403 aunque el id no exista
    _ensure_self_or_admin(user_id, access)
    user = _staff(user_id)
    if user is None:
        raise _not_found()
    return _to_user_out(user)


@router.put("/{user_id}", response_model=UserOut)
def edit_user(
    user_id: str,
    payload: UserUpdate,
    access: Access = Depends(get_access),
    auditor: Auditor = Depends(get_auditor),
):
    _ensure_self_or_admin(user_id, access)
    if ADMIN_ONLY_FIELDS & payload.model_fields_set and not access.can(Capability.ADMINISTER):
        raise HTTPException(status_code=403, detail=ROLE_DENIED)
    changes_credentials = CREDENTIAL_FIELDS & payload.model_fields_set
    if changes_credentials and access.user["id"] == user_id:
        ensure_current_password(access.user, payload.current_password)
    if payload.is_active is False:
        _ensure_another_admin(user_id)

    try:
        user = update_user(user_id, payload)
    except EmailAlreadyExistsError:
        # Detail neutro: sin repetir el email
        raise HTTPException(status_code=409, detail="No se ha podido actualizar el email") from None
    if user is None:
        raise _not_found()
    if changes_credentials:
        # Un enlace pedido antes, quizá al email anterior, ya no debe servir
        invalidate_reset_tokens(user_id)
    # Qué campos, no sus valores: puede haber una contraseña
    auditor.record(
        "user.deactivated" if payload.is_active is False else "user.updated", "user", user_id,
        department_id=user.get("department_id"), fields=sorted(payload.model_fields_set - {"current_password"}),
    )
    return _to_user_out(user)


@router.patch("/{user_id}/assignment", response_model=UserOut)
def assign_user(
    user_id: str,
    payload: AssignmentUpdate,
    _access: Access = Depends(require(Capability.ADMINISTER)),
    auditor: Auditor = Depends(get_auditor),
):
    """Cambia el rol, el departamento o los dos. Cambiar uno no toca el otro."""
    changes = payload.model_dump(exclude_unset=True)
    if "role_id" in changes:
        role = get_row(roles_table, changes["role_id"])
        if role is None:
            raise HTTPException(status_code=422, detail="Ese rol no existe")
        if role["rank"] < MIN_RANK[Capability.ADMINISTER]:
            _ensure_another_admin(user_id)
    if changes.get("department_id") and get_row(departments_table, changes["department_id"]) is None:
        raise HTTPException(status_code=422, detail="Ese departamento no existe")
    before = _staff(user_id)
    user = assign(user_id, changes) if changes and before else before
    if before is None or user is None:
        raise _not_found()
    if changes:
        auditor.record(
            "user.assignment_changed", "user", user_id, department_id=user.get("department_id"),
            before={key: before.get(key) for key in changes}, after=changes,
        )
    return _to_user_out(user)


# Primero el permiso: a quien no puede borrar no se le pide que confirme
@router.delete(
    "/{user_id}", status_code=204,
    dependencies=[Depends(require(Capability.DELETE)), Depends(require_confirmation)],
)
def remove_user(user_id: str, auditor: Auditor = Depends(get_auditor)):
    """Borra el usuario y su perfil. Solo admin."""
    _ensure_another_admin(user_id)
    if not delete_user(user_id):
        raise _not_found()
    auditor.record("user.deleted", "user", user_id)
    return Response(status_code=204)
