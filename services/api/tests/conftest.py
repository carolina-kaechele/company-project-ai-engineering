"""Fixtures comunes de los tests de la API.

TinyDB se sustituye por almacenamiento en memoria ANTES de importar app: los tests
nunca abren ni crean archivos en services/api/data/.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest
from sqlmodel import SQLModel
import tinydb
from tinydb.storages import MemoryStorage

# Valor fijo para que los tests no dependan de services/api/.env
os.environ["SECRET_KEY"] = "test-secret-key-solo-para-tests-0001"
# Inventario: SQLite temporal en lugar de Supabase (los tests nunca tocan la BD real).
# TEST_DATABASE_URL permite pasarlos contra un PostgreSQL local de pruebas; nunca se
# usa el DATABASE_URL de .env (drop_all borra las tablas al acabar cada test)
_sqlite = Path(tempfile.mkdtemp(prefix="nexova-db-")) / "tests.db"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_sqlite}")

REPO_ROOT = Path(__file__).resolve().parents[3]
# scripts/ no es un paquete instalado: se importa desde su carpeta
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import local_mcp  # noqa: E402

os.environ.update(local_mcp.ENV)

# Checkpoints y traces del agente: carpeta temporal, nunca services/api/data/
os.environ["NEXOVA_DATA_DIR"] = tempfile.mkdtemp(prefix="nexova-tests-")

_TinyDB = tinydb.TinyDB
tinydb.TinyDB = lambda *args, **kwargs: _TinyDB(storage=MemoryStorage)

from fastapi.testclient import TestClient  # noqa: E402

from app import database  # noqa: E402
from app.access_catalog import Department, Role  # noqa: E402
from app.auth_models import UserCreate  # noqa: E402
from app.main import app  # noqa: E402
from app.services.access import ensure_access_data  # noqa: E402
from app.services.rate_limit import ALL_LIMITERS  # noqa: E402
from app.services.users import create_user  # noqa: E402

CSV_PATH = REPO_ROOT / "scripts" / "incidents-nexova.csv"


@pytest.fixture(autouse=True)
def clean_db():
    """Cada test empieza con todas las tablas vacías."""
    for db in (database.db, database.auth_db, database.incidents_db, database.internal_reports_db):
        db.drop_tables()
    ensure_access_data()
    database.create_db_and_tables()
    for limiter in ALL_LIMITERS:
        limiter.reset()
    yield
    SQLModel.metadata.drop_all(database.engine)


@pytest.fixture(scope="session")
def _mcp_processes(tmp_path_factory):
    log = tmp_path_factory.mktemp("mcp") / "server.log"
    with local_mcp.local_mcp(log):
        yield log


@pytest.fixture
def mcp_server(_mcp_processes, clean_db) -> Path:
    """El servidor MCP en marcha contra esta misma API. Devuelve la ruta de su log."""
    local_mcp.register_server()
    return _mcp_processes


@pytest.fixture
def client() -> TestClient:
    # raise_server_exceptions=False: los 500 llegan como respuesta, como en el navegador
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def register_user(client: TestClient):
    """Función que da de alta un usuario y devuelve su id."""

    def _register(
        email: str, password: str = "Password123",
        role: Role = Role.EMPLOYEE, department: Department | None = None, **extra,
    ) -> str:
        data = UserCreate(email=email, password=password, **extra)
        return create_user(data, role=role, department=department)["id"]

    return _register


@pytest.fixture
def login_ok(client: TestClient):
    """Función que dice si esas credenciales consiguen un token en /auth/login."""

    def _login_ok(email: str, password: str) -> bool:
        res = client.post("/auth/login", data={"username": email, "password": password})
        return res.status_code == 200 and "access_token" in res.json()

    return _login_ok


@pytest.fixture
def login_as(client: TestClient, register_user):
    """Función que da de alta un usuario y devuelve la cabecera con su token."""

    def _login_as(email: str, **extra) -> dict[str, str]:
        register_user(email, **extra)
        res = client.post("/auth/login", data={"username": email, "password": "Password123"})
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return _login_as


@pytest.fixture
def auth_headers(login_as) -> dict[str, str]:
    """Un admin: los tests de cada módulo no dependen de roles ni departamentos, que se
    prueban en test_permissions.py."""
    return login_as("qa@example.com", role=Role.ADMIN, department=Department.TECHNOLOGY)


@pytest.fixture
def employee_headers(login_as) -> dict[str, str]:
    return login_as("empleada@example.com", department=Department.CUSTOMER_SUPPORT)


@pytest.fixture
def admin_headers(login_as) -> dict[str, str]:
    return login_as("admin@example.com", role=Role.ADMIN)


@pytest.fixture
def seed():
    """Función que carga el CSV del analizador en la BD en memoria y devuelve el informe."""
    import seed_incidents
    from incidents_core.validation import load_csv

    rows = load_csv(CSV_PATH)
    return lambda: seed_incidents.run(
        rows, database.incidents_table, database.incident_seed_log_table
    )


@pytest.fixture
def seed_report(seed) -> dict:
    """Informe de una primera carga del CSV."""
    return seed()
