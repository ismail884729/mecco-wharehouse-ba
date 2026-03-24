"""
routers/warehouses.py — Warehouse location management.

GET    /warehouses        → list warehouses
POST   /warehouses        → create warehouse  (Admin)
GET    /warehouses/{id}   → get one warehouse
PATCH  /warehouses/{id}   → update warehouse  (Admin)
DELETE /warehouses/{id}   → deactivate        (Admin)
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User
from routers.deps import get_current_user, require_admin
from schemas import WarehouseCreate, WarehouseUpdate, WarehouseResponse

router = APIRouter()


# ── GET /warehouses ───────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[WarehouseResponse],
    summary        = "List all warehouses",
)
def list_warehouses(
    is_active : Optional[bool] = Query(True),
    skip      : int            = Query(0,   ge=0),
    limit     : int            = Query(100, ge=1, le=500),
    db        : Session        = Depends(get_db),
    _         : User           = Depends(get_current_user),
):
    """All authenticated users can view warehouse locations."""
    return crud.warehouse.list(db, is_active=is_active, skip=skip, limit=limit)


# ── POST /warehouses ──────────────────────────────────────────────────────────
@router.post(
    "/",
    response_model = WarehouseResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Create a new warehouse",
)
def create_warehouse(
    payload      : WarehouseCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    if crud.warehouse.get_by_name(db, payload.name):
        raise HTTPException(status_code=400, detail=f"Warehouse '{payload.name}' already exists.")
    wh = crud.warehouse.create(db, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(wh)
    return wh


# ── GET /warehouses/{id} ──────────────────────────────────────────────────────
@router.get(
    "/{warehouse_id}",
    response_model = WarehouseResponse,
    summary        = "Get a warehouse by ID",
)
def get_warehouse(
    warehouse_id : str,
    db           : Session = Depends(get_db),
    _            : User    = Depends(get_current_user),
):
    wh = crud.warehouse.get(db, warehouse_id)
    if not wh:
        raise HTTPException(status_code=404, detail="Warehouse not found.")
    return wh


# ── PATCH /warehouses/{id} ────────────────────────────────────────────────────
@router.patch(
    "/{warehouse_id}",
    response_model = WarehouseResponse,
    summary        = "Update warehouse details",
)
def update_warehouse(
    warehouse_id : str,
    payload      : WarehouseUpdate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    wh = crud.warehouse.update(db, warehouse_id, payload, actor_id=current_user.id)
    if not wh:
        raise HTTPException(status_code=404, detail="Warehouse not found.")
    db.commit()
    db.refresh(wh)
    return wh


# ── DELETE /warehouses/{id} ───────────────────────────────────────────────────
@router.delete(
    "/{warehouse_id}",
    status_code = status.HTTP_204_NO_CONTENT,
    summary     = "Deactivate a warehouse",
)
def deactivate_warehouse(
    warehouse_id : str,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    wh = crud.warehouse.deactivate(db, warehouse_id, actor_id=current_user.id)
    if not wh:
        raise HTTPException(status_code=404, detail="Warehouse not found.")
    db.commit()