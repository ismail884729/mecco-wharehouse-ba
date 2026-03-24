"""
routers/suppliers.py — Supplier / vendor directory.

GET    /suppliers        → list suppliers
POST   /suppliers        → create supplier  (Admin / Store Keeper)
GET    /suppliers/{id}   → get one supplier
PATCH  /suppliers/{id}   → update           (Admin / Store Keeper)
DELETE /suppliers/{id}   → deactivate       (Admin)
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User
from routers.deps import get_current_user, require_admin, require_keeper
from schemas import SupplierCreate, SupplierUpdate, SupplierResponse

router = APIRouter()


# ── GET /suppliers ────────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[SupplierResponse],
    summary        = "List all suppliers",
)
def list_suppliers(
    is_active : Optional[bool] = Query(True),
    skip      : int            = Query(0,   ge=0),
    limit     : int            = Query(100, ge=1, le=500),
    db        : Session        = Depends(get_db),
    _         : User           = Depends(get_current_user),
):
    return crud.supplier.list(db, is_active=is_active, skip=skip, limit=limit)


# ── POST /suppliers ───────────────────────────────────────────────────────────
@router.post(
    "/",
    response_model = SupplierResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Register a new supplier",
)
def create_supplier(
    payload      : SupplierCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    if crud.supplier.get_by_name(db, payload.name):
        raise HTTPException(status_code=400, detail=f"Supplier '{payload.name}' already exists.")
    s = crud.supplier.create(db, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(s)
    return s


# ── GET /suppliers/{id} ───────────────────────────────────────────────────────
@router.get(
    "/{supplier_id}",
    response_model = SupplierResponse,
    summary        = "Get a supplier by ID",
)
def get_supplier(
    supplier_id : str,
    db          : Session = Depends(get_db),
    _           : User    = Depends(get_current_user),
):
    s = crud.supplier.get(db, supplier_id)
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    return s


# ── PATCH /suppliers/{id} ─────────────────────────────────────────────────────
@router.patch(
    "/{supplier_id}",
    response_model = SupplierResponse,
    summary        = "Update supplier details",
)
def update_supplier(
    supplier_id  : str,
    payload      : SupplierUpdate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    s = crud.supplier.update(db, supplier_id, payload, actor_id=current_user.id)
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    db.commit()
    db.refresh(s)
    return s


# ── DELETE /suppliers/{id} ────────────────────────────────────────────────────
@router.delete(
    "/{supplier_id}",
    status_code = status.HTTP_204_NO_CONTENT,
    summary     = "Deactivate a supplier",
)
def deactivate_supplier(
    supplier_id  : str,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    s = crud.supplier.deactivate(db, supplier_id, actor_id=current_user.id)
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    db.commit()