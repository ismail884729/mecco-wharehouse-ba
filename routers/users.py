"""
routers/users.py — System user management (Admin only).

GET    /users            → list all users
POST   /users            → create a user
GET    /users/{id}       → get one user
PATCH  /users/{id}       → update user details
DELETE /users/{id}       → deactivate user (soft delete)
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User, UserRole
from routers.deps import get_current_user, require_admin
from schemas import UserCreate, UserUpdate, UserResponse

router = APIRouter()


# ── GET /users ────────────────────────────────────────────────────────────────
@router.get(
    "/",
    response_model = List[UserResponse],
    summary        = "List all system users",
)
def list_users(
    role      : Optional[UserRole] = Query(None, description="Filter by role"),
    is_active : Optional[bool]     = Query(True, description="Filter by active status"),
    skip      : int                = Query(0,    ge=0),
    limit     : int                = Query(100,  ge=1, le=500),
    db        : Session            = Depends(get_db),
    _         : User               = Depends(require_admin),
):
    """Return all WMS users. Admin only."""
    return crud.user.list(db, role=role, is_active=is_active, skip=skip, limit=limit)


# ── POST /users ───────────────────────────────────────────────────────────────
@router.post(
    "/",
    response_model = UserResponse,
    status_code    = status.HTTP_201_CREATED,
    summary        = "Create a new system user",
)
def create_user(
    payload      : UserCreate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    """
    Create a new WMS user account (Admin, Store Keeper, or Manager).
    Username and email must be unique. Password is hashed before storage.
    """
    if crud.user.get_by_username(db, payload.username):
        raise HTTPException(status_code=400, detail=f"Username '{payload.username}' is already taken.")
    if crud.user.get_by_email(db, payload.email):
        raise HTTPException(status_code=400, detail=f"Email '{payload.email}' is already registered.")

    user = crud.user.create(db, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(user)
    return user


# ── GET /users/{id} ───────────────────────────────────────────────────────────
@router.get(
    "/{user_id}",
    response_model = UserResponse,
    summary        = "Get a user by ID",
)
def get_user(
    user_id : str,
    db      : Session = Depends(get_db),
    _       : User    = Depends(require_admin),
):
    user = crud.user.get(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


# ── PATCH /users/{id} ────────────────────────────────────────────────────────
@router.patch(
    "/{user_id}",
    response_model = UserResponse,
    summary        = "Update user details",
)
def update_user(
    user_id      : str,
    payload      : UserUpdate,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    """Partially update a user. Only provided fields are changed."""
    user = crud.user.update(db, user_id, payload, actor_id=current_user.id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    db.commit()
    db.refresh(user)
    return user


# ── DELETE /users/{id} ───────────────────────────────────────────────────────
@router.delete(
    "/{user_id}",
    status_code = status.HTTP_204_NO_CONTENT,
    summary     = "Deactivate a user (soft delete)",
)
def deactivate_user(
    user_id      : str,
    db           : Session = Depends(get_db),
    current_user : User    = Depends(require_admin),
):
    """
    Soft-delete: sets is_active=False. The user can no longer log in
    but their data and audit history are preserved.
    """
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")
    user = crud.user.deactivate(db, user_id, actor_id=current_user.id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    db.commit()