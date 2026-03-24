"""
routers/employees.py — Technician & field staff management.

GET    /employees                    → list employees
POST   /employees                    → register employee
GET    /employees/{id}               → get employee profile
PATCH  /employees/{id}               → update employee
PATCH  /employees/{id}/status        → change employment status
DELETE /employees/{id}               → terminate employee (soft)
GET    /employees/{id}/history       → all items issued to this employee
GET    /employees/search/{query}     → search by name / employee_no
"""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, EmploymentStatus
from routers.deps import get_current_user, require_admin, require_keeper
from schemas import (
    EmployeeCreate, EmployeeUpdate, EmployeeResponse,
    EmployeeSummary, EmployeeItemHistory, StockTransactionResponse,
)

router = APIRouter()


# ── GET /employees ────────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[EmployeeResponse],
    summary        = "List all employees / technicians",
)
def list_employees(
    department        : Optional[str]              = Query(None, description="Filter by department"),
    employment_status : Optional[EmploymentStatus] = Query(None, description="Filter by status"),
    search            : Optional[str]              = Query(None, description="Search name or employee_no"),
    skip              : int                        = Query(0,   ge=0),
    limit             : int                        = Query(100, ge=1, le=500),
    db                : Session                    = Depends(get_db),
    _                 : User                       = Depends(get_current_user),
):
    """
    List employees. For the Stock Out dropdown, filter by:
        employment_status=active
    to only show employees who can currently receive items.
    """
    return crud.employee.list(
        db,
        department        = department,
        employment_status = employment_status,
        search            = search,
        skip              = skip,
        limit             = limit,
    )


# ── POST /employees ───────────────────────────────────────────────────────────
@router.post(
    "/",
    response_model = EmployeeResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Register a new employee / technician",
)
def create_employee(
    payload      : EmployeeCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """
    Register a technician or field staff member.
    Leave `employee_no` blank to auto-generate (e.g. EMP-001).
    National ID and Zanzibar ID must be unique if provided.
    """
    if payload.national_id and crud.employee.get_by_national_id(db, payload.national_id):
        raise HTTPException(status_code=400, detail=f"National ID '{payload.national_id}' is already registered.")
    if payload.zanzibar_id and crud.employee.get_by_zanzibar_id(db, payload.zanzibar_id):
        raise HTTPException(status_code=400, detail=f"Zanzibar ID '{payload.zanzibar_id}' is already registered.")

    emp = crud.employee.create(db, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(emp)
    return emp


# ── GET /employees/{id} ───────────────────────────────────────────────────────
@router.get(
    "/{employee_id}",
    response_model = EmployeeResponse,
    summary        = "Get an employee profile by ID",
)
def get_employee(
    employee_id : str,
    db          : Session = Depends(get_db),
    _           : User    = Depends(get_current_user),
):
    emp = crud.employee.get(db, employee_id)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return emp


# ── PATCH /employees/{id} ────────────────────────────────────────────────────
@router.patch(
    "/{employee_id}",
    response_model = EmployeeResponse,
    summary        = "Update employee profile",
)
def update_employee(
    employee_id  : str,
    payload      : EmployeeUpdate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_keeper),
):
    """Partially update an employee record. Only provided fields are changed."""
    emp = crud.employee.update(db, employee_id, payload, actor_id=current_user.id)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    db.commit()
    db.refresh(emp)
    return emp


# ── PATCH /employees/{id}/status ─────────────────────────────────────────────
@router.patch(
    "/{employee_id}/status",
    response_model = EmployeeResponse,
    summary        = "Change employment status (suspend, terminate, reinstate)",
)
def change_employee_status(
    employee_id       : str,
    employment_status : EmploymentStatus = Query(..., description="New employment status"),
    date_left         : Optional[date]   = Query(None, description="Date employee left (for TERMINATED)"),
    db                : Session          = Depends(get_db),
    current_user      : User             = Depends(require_admin),
):
    """
    Change an employee's employment status:
    - **active**     → can receive items normally
    - **on_leave**   → temporarily blocked from receiving items
    - **suspended**  → blocked from receiving items pending investigation
    - **terminated** → permanently blocked; date_left is recorded
    """
    emp = crud.employee.change_status(
        db, employee_id,
        new_status = employment_status,
        date_left  = date_left,
        actor_id   = current_user.id,
    )
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    db.commit()
    db.refresh(emp)
    return emp


# ── DELETE /employees/{id} ───────────────────────────────────────────────────
@router.delete(
    "/{employee_id}",
    status_code = status.HTTP_204_NO_CONTENT,
    summary     = "Terminate an employee (sets status to TERMINATED)",
)
def terminate_employee(
    employee_id  : str,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    """
    Soft-delete: sets employment_status to TERMINATED and records today as date_left.
    All historical transaction data is preserved.
    """
    emp = crud.employee.change_status(
        db, employee_id,
        new_status = EmploymentStatus.TERMINATED,
        date_left  = date.today(),
        actor_id   = current_user.id,
    )
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    db.commit()


# ── GET /employees/{id}/history ───────────────────────────────────────────────
@router.get(
    "/{employee_id}/history",
    response_model = EmployeeItemHistory,
    summary        = "All items ever issued to this employee",
)
def get_employee_history(
    employee_id : str,
    skip        : int     = Query(0,   ge=0),
    limit       : int     = Query(100, ge=1, le=500),
    db          : Session = Depends(get_db),
    _           : User    = Depends(get_current_user),
):
    """
    Returns the complete stock-out history for an employee.
    Used to answer: "What items has Ali Juma taken from the warehouse?"
    Also triggered when scanning a barcoded item to see who is responsible.
    """
    emp = crud.employee.get(db, employee_id)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")

    txs = crud.employee.get_item_history(db, employee_id, skip=skip, limit=limit)
    total = len(crud.employee.get_item_history(db, employee_id, skip=0, limit=100_000))

    return EmployeeItemHistory(
        employee           = EmployeeSummary.model_validate(emp),
        total_items_issued = total,
        transactions       = [StockTransactionResponse.model_validate(tx) for tx in txs],
    )