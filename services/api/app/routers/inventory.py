"""Router de inventario (ticket NXV-0201). Todas las rutas bajo /inventory.

- Datos de negocio en Supabase: sesión SQLModel por petición con Depends(get_db).
- Permisos: rol en require() y departamento según la categoría del activo.
  El `id` del usuario (TinyDB) se guarda como user_uuid.
- Todas las rutas exigen token (también los GET): el BRIEFING de Nexova no declara
  ninguna lectura pública y el backoffice siempre llama con Bearer.
- Se responde siempre con schemas de app/schemas.py, nunca con modelos ORM.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.access_catalog import ASSET_DEPARTMENTS, Capability
from app.auditing import Auditor, get_auditor
from app.database import get_db
from app.inventory_catalog import AssetCategory, Office
from app.permissions import Access, require
from app.schemas import (
    AssetCreate,
    AssetEntryCreate,
    AssetEntryRead,
    AssetExitCreate,
    AssetExitRead,
    AssetRead,
    OrderRead,
)
from app.services import inventory
from app.services.inventory import InventoryError

router = APIRouter(
    prefix="/inventory",
    tags=["inventory"],
)


def _asset_department(access: Access, session: Session, asset_id: int) -> str | None:
    """El departamento del activo; 403 si es de otro. Si no existe, decide después el servicio."""
    asset = inventory.get_asset(session, asset_id)
    if asset is None:
        return None
    access.ensure_department(ASSET_DEPARTMENTS[asset.category])
    return ASSET_DEPARTMENTS[asset.category]


def _http(error: InventoryError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.detail)


@router.get("/products", response_model=list[AssetRead])
def list_products(
    office: Office | None = None,
    category: AssetCategory | None = None,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.READ)),
) -> list[AssetRead]:
    """Todos los activos con su current_stock calculado. Filtros opcionales: office, category."""
    assets = inventory.list_assets(session, office=office, category=category)
    return [asset for asset in assets if access.sees(ASSET_DEPARTMENTS[asset.category])]


@router.post("/products", response_model=AssetRead, status_code=201)
def create_product(
    data: AssetCreate,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.CREATE)),
    auditor: Auditor = Depends(get_auditor),
) -> AssetRead:
    """Registra un activo nuevo. Empieza con stock 0: solo sube con entradas."""
    access.ensure_department(ASSET_DEPARTMENTS[data.category])
    try:
        asset = inventory.create_asset(session, data)
    except InventoryError as error:
        raise _http(error) from None
    auditor.record(
        "asset.created", "asset", asset.id, department_id=ASSET_DEPARTMENTS[data.category], sku=asset.sku
    )
    return asset


@router.get("/products/{asset_id}", response_model=AssetRead)
def get_product(
    asset_id: int,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.READ)),
) -> AssetRead:
    asset = inventory.get_asset(session, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Activo {asset_id} no encontrado")
    access.ensure_department(ASSET_DEPARTMENTS[asset.category])
    return asset


@router.post("/orders/inbound", response_model=AssetEntryRead, status_code=201)
def create_inbound_order(
    data: AssetEntryCreate,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.CREATE)),
    auditor: Auditor = Depends(get_auditor),
) -> AssetEntryRead:
    """Registra una entrega de activos (AssetEntry)."""
    department_id = _asset_department(access, session, data.asset_id)
    try:
        entry = inventory.create_entry(session, data, user_uuid=access.user["id"])
    except InventoryError as error:
        raise _http(error) from None
    auditor.record(
        "asset.inbound", "asset", data.asset_id, department_id=department_id, quantity=data.quantity
    )
    return AssetEntryRead.model_validate(entry, from_attributes=True)


@router.post("/orders/outbound", response_model=AssetExitRead, status_code=201)
def create_outbound_order(
    data: AssetExitCreate,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.CREATE)),
    auditor: Auditor = Depends(get_auditor),
) -> AssetExitRead:
    """Registra una asignación o consumo (AssetExit). 400 si no hay stock suficiente."""
    department_id = _asset_department(access, session, data.asset_id)
    try:
        exit_ = inventory.create_exit(session, data, user_uuid=access.user["id"])
    except InventoryError as error:
        raise _http(error) from None
    auditor.record(
        "asset.outbound", "asset", data.asset_id, department_id=department_id, quantity=data.quantity
    )
    return AssetExitRead.model_validate(exit_, from_attributes=True)


@router.get("/orders", response_model=list[OrderRead])
def list_orders(
    office: Office | None = None,
    session: Session = Depends(get_db),
    access: Access = Depends(require(Capability.READ)),
) -> list[OrderRead]:
    """Entradas y salidas con los datos del activo y el user_uuid, más recientes primero."""
    orders = inventory.list_orders(session, office=office)
    return [order for order in orders if access.sees(ASSET_DEPARTMENTS[order.asset.category])]
