from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.graph import get_graph
from app.body_limit import BodyLimitMiddleware
from app.config import settings
from app.database import create_db_and_tables
from app.deps import limit_writes
from app.errors import register_error_handlers
from app.monitor import start_monitor
from app.routers import (
    access,
    agent,
    audit,
    auth,
    candidates,
    chat,
    financial_close,
    incidents,
    internal_reports,
    inventory,
    knowledge,
    memory,
    oauth,
    onboarding,
    profiles,
    rfp,
    rfp_approvals,
    supplier_contracts,
    suppliers,
    users,
)
from app.services.access import ensure_access_data
from app.services.rfp import fail_interrupted


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Al arrancar: crea en Supabase las tablas de inventario que falten
    # (SQLModel.metadata.create_all). TinyDB no necesita inicialización.
    create_db_and_tables()
    # Compila el grafo del agente ahora: un error de estructura impide arrancar
    get_graph()
    # Roles y departamentos del BRIEFING, y migración de los usuarios de antes
    ensure_access_data()
    fail_interrupted()
    monitor = start_monitor()
    yield
    monitor.set()


app = FastAPI(title="Nexova API", version="0.1.0", lifespan=lifespan)
# Antes de CORSMiddleware: así el 500 de los errores no controlados pasa por CORS
register_error_handlers(app)
# Después: por fuera de los manejadores, para cortar antes de leer nada
app.add_middleware(BodyLimitMiddleware)

# El backoffice (Next.js) corre en localhost:3000 durante el desarrollo
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# Sin sesión obligatoria, o con sus propios límites
app.include_router(auth.router)
app.include_router(oauth.router)
app.include_router(candidates.router)
app.include_router(audit.router)
app.include_router(knowledge.router)
app.include_router(agent.router)
app.include_router(chat.router)
# El resto del backoffice: un tope de escrituras por usuario
for backoffice in (
    financial_close, supplier_contracts, onboarding, memory, users, access, internal_reports, profiles, incidents, suppliers, inventory, rfp, rfp_approvals
):
    app.include_router(backoffice.router, dependencies=[Depends(limit_writes)])


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
