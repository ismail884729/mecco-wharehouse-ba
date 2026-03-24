"""
routers/stock_transactions.py — All stock movement operations.

POST  /transactions/stock-in         → receive items from supplier
POST  /transactions/stock-out        → issue items to employee
POST  /transactions/transfer         → move stock between warehouses
POST  /transactions/adjust           → manual stock correction (Admin)

GET   /transactions                  → list transactions (with filters)
GET   /transactions/{id}             → get one transaction

GET   /reports/dashboard             → dashboard summary (Manager/Admin)
GET   /reports/daily                 → daily stock report
GET   /reports/monthly               → monthly usage report
GET   /reports/low-stock             → low stock report
GET   /reports/suppliers             → supplier report
GET   /reports/items/{id}/movement   → item movement report
"""

from datetime import date, datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi import UploadFile, File, Form
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, TransactionType
from routers.deps import get_current_user, require_admin, require_keeper, require_manager
from schemas import (
    StockInCreate, StockOutCreate, TransferCreate, AdjustmentCreate,
    StockTransactionResponse,
    DailyStockReportRow, MonthlyUsageReportRow, LowStockReportRow,
    SupplierReportRow, ItemMovementReportRow,
    DashboardSummary,
)
from settings import settings
import os
import uuid
import shutil

router = APIRouter()


# ══════════════════════════════════════════════════════════════════════════════
# STOCK MOVEMENTS
# ══════════════════════════════════════════════════════════════════════════════

# ── POST /transactions/stock-in ───────────────────────────────────────────────
@router.post(
    "/stock-in",
    response_model = StockTransactionResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Stock In — receive items from a supplier",
)
def stock_in(
    payload      : StockInCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """
    Record items received from a supplier (§4.2).

    - Adds quantity to the item's current stock level.
    - Records a permanent transaction entry in the inventory log.
    - Automatically resolves any active low-stock or out-of-stock alerts.
    - Optionally upload a delivery note / invoice file path.
    """
    try:
        tx = crud.transaction.stock_in(db, payload, processed_by_id=current_user.id)
        db.commit()
        db.refresh(tx)
        return tx
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── POST /transactions/stock-in/upload ───────────────────────────────────────
@router.post(
    "/stock-in/upload",
    response_model = StockTransactionResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Stock In (with file) — receive items and upload delivery note",
)
def stock_in_upload(
    item_id      : str                = Form(...),
    quantity     : int                = Form(...),
    warehouse_id : str                = Form(...),
    supplier_id  : Optional[str]      = Form(None),
    reference_number : Optional[str]  = Form(None),
    transaction_date : Optional[str]  = Form(None),
    notes        : Optional[str]      = Form(None),
    invoice_file : Optional[UploadFile] = File(None),
    db           : Session            = Depends(get_db),
    current_user : User               = Depends(require_keeper),
):
    """
    Multipart endpoint to receive items and upload an invoice or delivery note file.

    Fields (form-data): item_id, quantity, warehouse_id, optional supplier_id,
    reference_number, transaction_date (ISO string), notes, and invoice_file.
    """
    # Save uploaded file (if provided) with validation
    invoice_path: Optional[str] = None
    if invoice_file is not None:
        # validate content type
        if invoice_file.content_type not in settings.ALLOWED_UPLOAD_CONTENT_TYPES:
            raise HTTPException(status_code=400, detail=f"File type {invoice_file.content_type} not allowed.")

        # read size safely
        invoice_file.file.seek(0, os.SEEK_END)
        size = invoice_file.file.tell()
        invoice_file.file.seek(0)
        if size > settings.MAX_UPLOAD_SIZE_BYTES:
            raise HTTPException(status_code=400, detail=f"File too large. Max {settings.MAX_UPLOAD_SIZE_BYTES} bytes allowed.")

        uploads_dir = os.path.join(os.getcwd(), settings.UPLOADS_DIR, settings.UPLOADS_INVOICES_SUBDIR)
        os.makedirs(uploads_dir, exist_ok=True)
        try:
            # attempt to make uploads directory private (best-effort)
            os.chmod(uploads_dir, 0o700)
        except Exception:
            pass

        filename = f"{uuid.uuid4().hex}_{os.path.basename(invoice_file.filename)}"
        dest_path = os.path.join(uploads_dir, filename)
        try:
            with open(dest_path, "wb") as buffer:
                shutil.copyfileobj(invoice_file.file, buffer)
        finally:
            invoice_file.file.close()
        # store relative path
        invoice_path = os.path.relpath(dest_path)

    # parse transaction_date if provided, otherwise use now
    tx_date = datetime.fromisoformat(transaction_date) if transaction_date else datetime.utcnow()

    payload = StockInCreate(
        item_id = item_id,
        quantity = quantity,
        warehouse_id = warehouse_id,
        supplier_id = supplier_id,
        reference_number = reference_number,
        invoice_or_delivery_note = invoice_path,
        transaction_date = tx_date,
        notes = notes,
    )

    try:
        tx = crud.transaction.stock_in(db, payload, processed_by_id=current_user.id)
        db.commit()
        db.refresh(tx)
        return tx
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── POST /transactions/stock-out ──────────────────────────────────────────────
@router.post(
    "/stock-out",
    response_model = StockTransactionResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Stock Out — issue items to an employee",
)
def stock_out(
    payload      : StockOutCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """
    Issue items to a MECCO employee for a project (§4.3).

    - The Store Keeper selects the employee from the dropdown (employee_id).
    - Employee name and department are auto-populated from the Employee record.
    - Deducts quantity from the item's stock level.
    - Records who took the item, for which project, and when.
    - Raises a low-stock alert if quantity drops below the minimum threshold.
    - Rejects the request if the employee is SUSPENDED or TERMINATED.
    """
    try:
        tx = crud.transaction.stock_out(db, payload, processed_by_id=current_user.id)
        db.commit()
        db.refresh(tx)
        return tx
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── POST /transactions/transfer ───────────────────────────────────────────────
@router.post(
    "/transfer",
    response_model = StockTransactionResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Transfer — move stock between warehouses",
)
def transfer(
    payload      : TransferCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """
    Transfer a stock item from one MECCO warehouse to another (§4.7).

    - Item quantity does not change — only the warehouse assignment changes.
    - Both source and destination warehouses are recorded in the transaction.
    - Source and destination must be different warehouses.
    """
    try:
        tx = crud.transaction.transfer(db, payload, processed_by_id=current_user.id)
        db.commit()
        db.refresh(tx)
        return tx
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── POST /transactions/adjust ─────────────────────────────────────────────────
@router.post(
    "/adjust",
    response_model = StockTransactionResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Adjust — manual stock correction after physical stock-take",
)
def adjustment(
    payload      : AdjustmentCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    """
    Correct a stock discrepancy after a physical stock-take. Admin only.

    - Sets the item quantity to the verified physical count.
    - Records the before/after difference as an ADJUSTMENT transaction.
    - A reason note is mandatory for the audit trail.
    """
    try:
        tx = crud.transaction.adjustment(db, payload, processed_by_id=current_user.id)
        db.commit()
        db.refresh(tx)
        return tx
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ══════════════════════════════════════════════════════════════════════════════
# TRANSACTION QUERIES
# ══════════════════════════════════════════════════════════════════════════════

# ── GET /transactions ─────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[StockTransactionResponse],
    summary        = "List stock transactions with filters",
)
def list_transactions(
    item_id          : Optional[str]             = Query(None),
    warehouse_id     : Optional[str]             = Query(None),
    employee_id      : Optional[str]             = Query(None),
    transaction_type : Optional[TransactionType] = Query(None),
    date_from        : Optional[date]            = Query(None),
    date_to          : Optional[date]            = Query(None),
    skip             : int                       = Query(0,   ge=0),
    limit            : int                       = Query(100, ge=1, le=500),
    db               : Session                   = Depends(get_db),
    _                : User                      = Depends(get_current_user),
):
    """
    Retrieve stock transactions. Supports all filter combinations.
    Results are returned newest-first.
    """
    return crud.transaction.list(
        db,
        item_id          = item_id,
        warehouse_id     = warehouse_id,
        employee_id      = employee_id,
        transaction_type = transaction_type,
        date_from        = date_from,
        date_to          = date_to,
        skip             = skip,
        limit            = limit,
    )


# ── GET /transactions/{id} ────────────────────────────────────────────────────
@router.get(
    "/{transaction_id}",
    response_model = StockTransactionResponse,
    summary        = "Get a single transaction by ID",
)
def get_transaction(
    transaction_id : str,
    db             : Session = Depends(get_db),
    _              : User    = Depends(get_current_user),
):
    tx = crud.transaction.get(db, transaction_id)
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return tx


# ══════════════════════════════════════════════════════════════════════════════
# REPORTS & DASHBOARD  (§4.8 / §4.9)
# ══════════════════════════════════════════════════════════════════════════════

# ── GET /reports/dashboard ────────────────────────────────────────────────────
@router.get(
    "/reports/dashboard",
    response_model = DashboardSummary,
    summary        = "Dashboard — KPIs, top items, recent transactions",
)
def dashboard(
    db : Session = Depends(get_db),
    _  : User    = Depends(require_manager),
):
    """
    Full dashboard payload for the Manager view (§4.9):
      - Total item count
      - Active low-stock and out-of-stock alert counts
      - Stock breakdown by category and warehouse
      - Top 10 most issued items (last 30 days)
      - 10 most recent transactions
    """
    return crud.dashboard.get_summary(db)


# ── GET /reports/daily ────────────────────────────────────────────────────────
@router.get(
    "/reports/daily",
    response_model = List[DailyStockReportRow],
    summary        = "Daily Stock Report — all movements for one day",
)
def daily_report(
    report_date : date    = Query(..., description="Date to report on e.g. 2026-03-13"),
    db          : Session = Depends(get_db),
    _           : User    = Depends(require_manager),
):
    """All stock in and stock out movements for a selected day. Exportable to Excel."""
    return crud.report.daily_stock(db, report_date)


# ── GET /reports/monthly ──────────────────────────────────────────────────────
@router.get(
    "/reports/monthly",
    response_model = List[MonthlyUsageReportRow],
    summary        = "Monthly Usage Report — consumption by department/project",
)
def monthly_report(
    year  : int     = Query(..., ge=2020, le=2100, description="Year e.g. 2026"),
    month : int     = Query(..., ge=1,    le=12,   description="Month number e.g. 3"),
    db    : Session = Depends(get_db),
    _     : User    = Depends(require_manager),
):
    """Items consumed in a given month, broken down by department and project."""
    return crud.report.monthly_usage(db, year, month)


# ── GET /reports/low-stock ────────────────────────────────────────────────────
@router.get(
    "/reports/low-stock",
    response_model = List[LowStockReportRow],
    summary        = "Low Stock Report — items below minimum stock level",
)
def low_stock_report(
    db : Session = Depends(get_db),
    _  : User    = Depends(get_current_user),
):
    """All items currently at or below their minimum stock threshold, sorted by deficit."""
    return crud.report.low_stock(db)


# ── GET /reports/suppliers ────────────────────────────────────────────────────
@router.get(
    "/reports/suppliers",
    response_model = List[SupplierReportRow],
    summary        = "Supplier Report — delivery history per supplier",
)
def supplier_report(
    supplier_id : Optional[str] = Query(None, description="Filter to a single supplier"),
    db          : Session       = Depends(get_db),
    _           : User          = Depends(require_manager),
):
    """History of items received from each supplier. Exportable to Excel."""
    return crud.report.supplier_report(db, supplier_id=supplier_id)


# ── GET /reports/items/{id}/movement ─────────────────────────────────────────
@router.get(
    "/reports/items/{item_id}/movement",
    response_model = List[ItemMovementReportRow],
    summary        = "Item Movement Report — full transaction history for one item",
)
def item_movement_report(
    item_id   : str,
    date_from : Optional[date] = Query(None),
    date_to   : Optional[date] = Query(None),
    db        : Session        = Depends(get_db),
    _         : User           = Depends(get_current_user),
):
    """
    Complete in/out history for a specific item — the full movement ledger.
    Exportable to Excel.
    """
    if not crud.item.get(db, item_id):
        raise HTTPException(status_code=404, detail="Item not found.")
    return crud.report.item_movement(db, item_id, date_from=date_from, date_to=date_to)