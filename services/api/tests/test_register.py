"""POST /users (registro): quién puede crear una cuenta y cómo queda guardada.

El email duplicado ya está cubierto en test_users_api.py (409 neutro).
"""
from app.database import users_table
from app.security import verify_password
from app.services.users import get_user_by_email

EMAIL = "nueva@example.com"
PASSWORD = "Password123"


def register(client, headers, **payload):
    return client.post("/users", json={"email": EMAIL, "password": PASSWORD, **payload}, headers=headers)


def test_solo_un_admin_da_de_alta(client, employee_headers):
    assert register(client, {}).status_code == 401
    assert register(client, employee_headers).status_code == 403
    assert get_user_by_email(EMAIL) is None


def test_registro_valido_crea_usuario_activo_con_rol_user_y_hash(client, admin_headers):
    res = register(client, admin_headers)

    assert res.status_code == 201
    user = get_user_by_email(EMAIL)
    assert user is not None
    assert user["id"] == res.json()["id"]
    assert (user["role_id"], user["department_id"]) == ("role_employee", None)
    assert user["is_active"] is True
    # En la BD nunca queda la contraseña en claro, pero el hash sí la verifica
    assert user["hashed_password"] != PASSWORD
    assert PASSWORD not in user["hashed_password"]
    assert verify_password(PASSWORD, user["hashed_password"])


def test_registro_contrasena_de_8_caracteres_se_acepta(client, admin_headers, login_ok):
    assert register(client, admin_headers, password="a" * 8).status_code == 201
    assert login_ok(EMAIL, "a" * 8)


def test_registro_contrasena_de_7_caracteres_se_rechaza(client, admin_headers):
    res = register(client, admin_headers, password="a" * 7)

    assert res.status_code == 422
    assert get_user_by_email(EMAIL) is None


def test_registro_email_en_mayusculas_se_guarda_en_minusculas(client, admin_headers, login_ok):
    assert register(client, admin_headers, email="Nueva.Persona@Example.COM").status_code == 201

    user = get_user_by_email("nueva.persona@example.com")
    assert user is not None
    assert user["email"] == "nueva.persona@example.com"
    assert login_ok("nueva.persona@example.com", PASSWORD)


def test_registro_con_rol_admin_se_rechaza_sin_crear_usuario(client, admin_headers):
    res = register(client, admin_headers, role="admin")

    assert res.status_code == 422
    assert [u["email"] for u in users_table.all()] == ["admin@example.com"]


def test_registro_contrasena_de_mas_de_72_bytes_se_rechaza(client, admin_headers):
    # 37 caracteres pero 74 bytes en UTF-8: el límite de bcrypt es en bytes
    res = register(client, admin_headers, password="ñ" * 37)

    assert res.status_code == 422
    assert get_user_by_email(EMAIL) is None


def test_registro_contrasena_de_exactamente_72_bytes_se_acepta(client, admin_headers, login_ok):
    # Frontera del límite anterior: 36 "ñ" son 72 bytes justos
    assert register(client, admin_headers, password="ñ" * 36).status_code == 201
    assert login_ok(EMAIL, "ñ" * 36)
