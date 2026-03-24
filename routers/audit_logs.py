"""
routers/audit_logs.py — System audit log (Admin only).

GET  /audit-logs        → list audit entries with filters
GET  /audit-logs/{id}   → get a single audit entry

The audit log is read-only. Entries are written automatically by
every mutating CRUD operation — never by the router directly.
"""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, AuditAction
from routers.deps import require_admin
from schemas import AuditLogResponse

router = APIRouter()


# ── GET /audit-logs ───────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[AuditLogResponse],
    summary        = "Browse the system audit log",
)
def list_audit_logs(
    user_id       : Optional[str]         = Query(None, description="Filter by user who performed the action"),
    action        : Optional[AuditAction] = Query(None, description="Filter by action type"),
    resource_type : Optional[str]         = Query(None, description="Filter by resource e.g. Item, User, StockTransaction"),
    date_from     : Optional[date]        = Query(None, description="Start date (inclusive)"),
    date_to       : Optional[date]        = Query(None, description="End date (inclusive)"),
    skip          : int                   = Query(0,   ge=0),
    limit         : int                   = Query(200, ge=1, le=1000),
    db            : Session               = Depends(get_db),
    _             : User                  = Depends(require_admin),
):
    """
    Read the permanent system audit log (§4.10). Admin only.

    Every action is recorded with the date, time, user, and a plain-English
    description. Results are returned newest-first.

    Sample entries:
      12/03/2026 09:14 | Store Keeper | Received 20 Routers from supplier (Stock In)
      12/03/2026 11:30 | Store Keeper | Issued 2 Routers to Technician Ali — Project X
      13/03/2026 08:05 | Admin        | Created new user account for Store Keeper 2
      13/03/2026 14:20 | Manager      | Exported Monthly Usage Report — February 2026
    """
    return crud.audit_log.list(
        db,
        user_id       = user_id,
        action        = action,
        resource_type = resource_type,
        date_from     = date_from,
        date_to       = date_to,
        skip          = skip,
        limit         = limit,
    )


# ── GET /audit-logs/{id} ─────────────────────────────────────────────────────
@router.get(
    "/{log_id}",
    response_model = AuditLogResponse,
    summary        = "Get a single audit log entry by ID",
)
def get_audit_log(
    log_id : str,
    db     : Session = Depends(get_db),
    _      : User    = Depends(require_admin),
):
    entry = crud.audit_log.get(db, log_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Audit log entry not found.")
    return entry