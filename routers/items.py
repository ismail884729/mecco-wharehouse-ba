"""
routers/items.py — Inventory item management + barcode scan + label.

GET    /items                        → list / search items
POST   /items                        → create item
GET    /items/{id}                   → get item by ID
PATCH  /items/{id}                   → update item
DELETE /items/{id}                   → deactivate item
GET    /items/barcode/{barcode}      → scan barcode → item + who has it
GET    /items/{id}/label             → generate label/sticker data
GET    /items/{id}/ledger            → inventory ledger for one item
GET    /items/{id}/last-holder       → last employee to receive this item
"""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, ItemCategory
from routers.deps import get_current_user, require_admin, require_keeper, require_manager
from schemas import (
    ItemCreate, ItemUpdate, ItemResponse, ItemLabelSchema,
    InventoryLedgerRow, EmployeeSummary,
)
from schemas import BarcodeScanResponse, StockTransactionResponse
from utils.barcode import generate_barcode_image
from settings import settings
from fastapi.responses import StreamingResponse
from io import BytesIO

router = APIRouter()


# ── GET /items ────────────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[ItemResponse],
    summary        = "List / search inventory items",
)
def list_items(
    warehouse_id   : Optional[str]          = Query(None, description="Filter by warehouse"),
    category       : Optional[ItemCategory] = Query(None, description="Filter by category"),
    is_active      : Optional[bool]         = Query(True),
    low_stock_only : bool                   = Query(False, description="Show only items below minimum stock"),
    search         : Optional[str]          = Query(None, description="Search by item name or code"),
    skip           : int                    = Query(0,   ge=0),
    limit          : int                    = Query(100, ge=1, le=500),
    db             : Session                = Depends(get_db),
    _              : User                   = Depends(get_current_user),
):
    """
    Flexible item listing. Combine filters freely.
    Use `low_stock_only=true` to see items that need reordering.
    Use `search=router` to find items by name or code.
    """
    return crud.item.list(
        db,
        warehouse_id   = warehouse_id,
        category       = category,
        is_active      = is_active,
        low_stock_only = low_stock_only,
        search         = search,
        skip           = skip,
        limit          = limit,
    )


# ── POST /items ───────────────────────────────────────────────────────────────
@router.post(
    "/",
    response_model = ItemResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Add a new inventory item",
)
def create_item(
    payload      : ItemCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """
    Register a new item in the inventory.
    Leave `item_code` blank to auto-generate (e.g. ITM-00001).
    Leave `barcode` blank if the item does not have a physical barcode yet.
    """
    if payload.barcode and crud.item.get_by_barcode(db, payload.barcode):
        raise HTTPException(status_code=400, detail=f"Barcode '{payload.barcode}' is already registered.")

    if not crud.warehouse.get(db, payload.warehouse_id):
        raise HTTPException(status_code=404, detail="Warehouse not found.")

    new_item = crud.item.create(db, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(new_item)
    return new_item


# ── GET /items/barcode/{barcode} ──────────────────────────────────────────────
@router.get(
    "/barcode/{barcode}",
    response_model = ItemResponse,
    summary        = "Scan a barcode — find item and last holder",
)
def scan_barcode(
    barcode : str,
    db      : Session = Depends(get_db),
    _       : User    = Depends(get_current_user),
):
    """
    Scan a physical barcode label. Returns the matching item.
    Use GET /items/{id}/last-holder to find who currently has it.
    """
    found = crud.item.get_by_barcode(db, barcode)
    if not found:
        raise HTTPException(status_code=404, detail=f"No item found with barcode '{barcode}'.")
    return found


# ── GET /items/{id} ───────────────────────────────────────────────────────────
@router.get(
    "/{item_id}",
    response_model = ItemResponse,
    summary        = "Get an item by ID",
)
def get_item(
    item_id : str,
    db      : Session = Depends(get_db),
    _       : User    = Depends(get_current_user),
):
    found = crud.item.get(db, item_id)
    if not found:
        raise HTTPException(status_code=404, detail="Item not found.")
    return found


# ── PATCH /items/{id} ────────────────────────────────────────────────────────
@router.patch(
    "/{item_id}",
    response_model = ItemResponse,
    summary        = "Update item details",
)
def update_item(
    item_id      : str,
    payload      : ItemUpdate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """Partially update an item. Only fields provided in the body are changed."""
    updated = crud.item.update(db, item_id, payload, actor_id=current_user.id)
    if not updated:
        raise HTTPException(status_code=404, detail="Item not found.")
    db.commit()
    db.refresh(updated)
    return updated


# ── DELETE /items/{id} ───────────────────────────────────────────────────────
@router.delete(
    "/{item_id}",
    status_code = status.HTTP_204_NO_CONTENT,
    summary     = "Deactivate an item (soft delete)",
)
def deactivate_item(
    item_id      : str,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    deactivated = crud.item.deactivate(db, item_id, actor_id=current_user.id)
    if not deactivated:
        raise HTTPException(status_code=404, detail="Item not found.")
    db.commit()


# ── GET /items/{id}/label ─────────────────────────────────────────────────────
@router.get(
    "/{item_id}/label",
    response_model = ItemLabelSchema,
    summary        = "Get label / sticker data for printing",
)
def get_item_label(
    item_id : str,
    db      : Session = Depends(get_db),
    _       : User    = Depends(get_current_user),
):
    """
    Returns all fields needed to print a barcode sticker label (§4.6):
    item name, item code, barcode, bin location, PR number, PO number, asset ID.
    """
    found = crud.item.get(db, item_id)
    if not found:
        raise HTTPException(status_code=404, detail="Item not found.")
    return ItemLabelSchema.model_validate(found)


# ── GET /items/{id}/ledger ────────────────────────────────────────────────────
@router.get(
    "/{item_id}/ledger",
    response_model = List[InventoryLedgerRow],
    summary        = "Inventory ledger — full movement history for one item",
)
def get_item_ledger(
    item_id   : str,
    date_from : Optional[date] = Query(None),
    date_to   : Optional[date] = Query(None),
    db        : Session        = Depends(get_db),
    _         : User           = Depends(get_current_user),
):
    """
    Returns the complete stock ledger for an item (§4.4):
      Date | Qty In | Qty Out | Balance | By
    Optionally filter by date range.
    """
    if not crud.item.get(db, item_id):
        raise HTTPException(status_code=404, detail="Item not found.")
    return crud.transaction.get_ledger(db, item_id=item_id, date_from=date_from, date_to=date_to)


# ── GET /items/{id}/last-holder ───────────────────────────────────────────────
@router.get(
    "/{item_id}/last-holder",
    response_model = Optional[EmployeeSummary],
    summary        = "Who last received this item? (barcode scan lookup)",
)
def get_last_holder(
    item_id : str,
    db      : Session = Depends(get_db),
    _       : User    = Depends(get_current_user),
):
    """
    Returns the employee who most recently received this item via stock-out.
    Used when a barcoded item is found outside the warehouse —
    scan it to instantly see who is responsible for it.
    Returns null if the item has never been issued.
    """
    if not crud.item.get(db, item_id):
        raise HTTPException(status_code=404, detail="Item not found.")
    employee = crud.item.get_last_issued_employee(db, item_id)
    if not employee:
        return None
    return EmployeeSummary.model_validate(employee)


@router.get(
    "/{item_id}/barcode",
    summary="Get barcode image (PNG) for an item",
)
def get_item_barcode(
    item_id: str,
    db: Session = Depends(get_db),
    _ : User = Depends(get_current_user),
):
    """
    Generate and return a PNG barcode image for the item.

    Uses the item's `barcode` field if present, otherwise `BARCODE_PREFIX + item_code`.
    Requires `python-barcode` and `Pillow` to be installed in the runtime. Tests
    may mock `generate_barcode_image` to avoid external deps.
    """
    found = crud.item.get(db, item_id)
    if not found:
        raise HTTPException(status_code=404, detail="Item not found.")

    value = found.barcode or f"{settings.BARCODE_PREFIX}{found.item_code}"
    try:
        png = generate_barcode_image(value, barcode_format=settings.BARCODE_FORMAT, dpi=settings.BARCODE_DPI)
    except ImportError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Barcode generation failed: {e}")

    return StreamingResponse(BytesIO(png), media_type="image/png")


@router.get(
    "/scan/{barcode}",
    response_model=BarcodeScanResponse,
    summary="Scan a barcode — manager view of device details",
)
def scan_barcode_manager(
    barcode: str,
    db: Session = Depends(get_db),
    _ : User = Depends(require_manager),
):
    """
    Manager-only barcode scan endpoint. Returns:
      - item details
      - last holder (employee summary) if any
      - recent transactions (newest-first, up to 10)
    """
    found = crud.item.get_by_barcode(db, barcode)
    if not found:
        raise HTTPException(status_code=404, detail=f"No item found with barcode '{barcode}'.")

    # last holder
    employee = crud.item.get_last_issued_employee(db, found.id)
    last_holder = EmployeeSummary.model_validate(employee) if employee else None

    # recent transactions
    txs = crud.transaction.list(db, item_id=found.id, limit=10)
    recent = [StockTransactionResponse.model_validate(tx) for tx in txs]

    return BarcodeScanResponse(item=ItemResponse.model_validate(found), last_holder=last_holder, recent_transactions=recent)