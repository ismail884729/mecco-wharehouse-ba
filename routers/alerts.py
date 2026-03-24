"""
routers/alerts.py — Stock alert management.

GET   /alerts          → list active alerts  (dashboard panel)
GET   /alerts/all      → list all alerts with filters
GET   /alerts/{id}     → get a single alert
PATCH /alerts/{id}     → resolve or dismiss an alert
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, AlertType, AlertStatus
from routers.deps import get_current_user, require_manager
from schemas import AlertResponse, AlertUpdateStatus

router = APIRouter()


# ── GET /alerts ───────────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[AlertResponse],
    summary        = "Active alerts — dashboard panel",
)
def list_active_alerts(
    skip  : int     = Query(0,   ge=0),
    limit : int     = Query(50,  ge=1, le=200),
    db    : Session = Depends(get_db),
    _     : User    = Depends(get_current_user),
):
    """
    Returns all currently ACTIVE alerts — items that are low in stock
    or completely out of stock. Displayed on the dashboard panel (§4.5).

    Example alert:
      "Network Cable stock is below 5 pcs — please reorder."
    """
    return crud.alert.list_active(db, skip=skip, limit=limit)


# ── GET /alerts/all ───────────────────────────────────────────────────────────
@router.get(
    "/all",
    response_model = List[AlertResponse],
    summary        = "All alerts — filterable history",
)
def list_all_alerts(
    item_id    : Optional[str]         = Query(None, description="Filter by item"),
    alert_type : Optional[AlertType]   = Query(None, description="low_stock or out_of_stock"),
    status_    : Optional[AlertStatus] = Query(None, alias="status",
                                               description="active, resolved, or dismissed"),
    skip       : int                   = Query(0,   ge=0),
    limit      : int                   = Query(100, ge=1, le=500),
    db         : Session               = Depends(get_db),
    _          : User                  = Depends(require_manager),
):
    """Full alert history with optional filters. Manager / Admin only."""
    return crud.alert.list_all(
        db,
        item_id    = item_id,
        alert_type = alert_type,
        status     = status_,
        skip       = skip,
        limit      = limit,
    )


# ── GET /alerts/{id} ─────────────────────────────────────────────────────────
@router.get(
    "/{alert_id}",
    response_model = AlertResponse,
    summary        = "Get a single alert by ID",
)
def get_alert(
    alert_id : str,
    db       : Session = Depends(get_db),
    _        : User    = Depends(get_current_user),
):
    found = crud.alert.get(db, alert_id)
    if not found:
        raise HTTPException(status_code=404, detail="Alert not found.")
    return found


# ── PATCH /alerts/{id} ───────────────────────────────────────────────────────
@router.patch(
    "/{alert_id}",
    response_model = AlertResponse,
    summary        = "Resolve or dismiss an alert",
)
def update_alert_status(
    alert_id     : str,
    payload      : AlertUpdateStatus,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_manager),
):
    """
    Update the status of an alert from the dashboard.

    - **resolved**  → stock has been replenished (auto-set by the system too)
    - **dismissed** → acknowledged by manager; no restock action needed right now
    """
    updated = crud.alert.update_status(db, alert_id, payload, actor_id=current_user.id)
    if not updated:
        raise HTTPException(status_code=404, detail="Alert not found.")
    db.commit()
    db.refresh(updated)
    return updated