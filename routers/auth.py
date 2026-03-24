"""
routers/auth.py — Authentication endpoints.

POST /auth/login    → exchange username+password for a JWT token
POST /auth/logout   → client-side token discard (stateless)
POST /auth/refresh  → re-issue token for the current user
POST /auth/change-password
GET  /auth/me       → return the current logged-in user profile
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

import crud
from database import get_db
from routers.deps import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    create_access_token,
    get_current_user,
    get_client_ip,
)
from schemas import TokenResponse, UserResponse, PasswordChange
from models import User, AuditAction
from database import get_db

router = APIRouter()


# ── POST /auth/login ──────────────────────────────────────────────────────────
@router.post(
    "/login",
    response_model = TokenResponse,
    summary        = "Login — get a JWT access token",
)
def login(
    form_data : OAuth2PasswordRequestForm = Depends(),
    db        : Session                   = Depends(get_db),
    ip        : str                       = Depends(get_client_ip),
):
    """
    Authenticate with username and password.
    Returns a Bearer token to use in the Authorization header of every request.

    - **username**: your WMS username
    - **password**: your WMS password
    """
    user = crud.user.authenticate(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code = status.HTTP_401_UNAUTHORIZED,
            detail      = "Incorrect username or password.",
            headers     = {"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(
        data           = {"sub": user.id, "role": user.role},
        expires_delta  = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    db.commit()

    return TokenResponse(
        access_token = token,
        token_type   = "bearer",
        expires_in   = ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user         = UserResponse.model_validate(user),
    )


# ── GET /auth/me ──────────────────────────────────────────────────────────────
@router.get(
    "/me",
    response_model = UserResponse,
    summary        = "Get current logged-in user profile",
)
def me(current_user: User = Depends(get_current_user)):
    """Return the profile of the currently authenticated user."""
    return current_user


# ── POST /auth/logout ─────────────────────────────────────────────────────────
@router.post(
    "/logout",
    summary = "Logout — discard token on client side",
)
def logout(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    JWT tokens are stateless — logout is handled by the client discarding the token.
    This endpoint writes an audit log entry and returns a confirmation message.
    """
    from models import AuditLog
    db.add(AuditLog(
        action        = AuditAction.LOGOUT,
        resource_type = "User",
        resource_id   = current_user.id,
        description   = f"User '{current_user.username}' logged out.",
        user_id       = current_user.id,
    ))
    db.commit()
    return {"message": "Logged out successfully. Please discard your token."}


# ── POST /auth/change-password ────────────────────────────────────────────────
@router.post(
    "/change-password",
    summary = "Change your own password",
)
def change_password(
    payload      : PasswordChange,
    current_user : User    = Depends(get_current_user),
    db           : Session = Depends(get_db),
):
    """
    Change the password of the currently authenticated user.
    Requires the current password for verification.
    """
    from crud import verify_password
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail      = "Current password is incorrect.",
        )
    crud.user.change_password(db, current_user.id, payload.new_password, actor_id=current_user.id)
    db.commit()
    return {"message": "Password changed successfully."}


# ── POST /auth/refresh ────────────────────────────────────────────────────────
@router.post(
    "/refresh",
    response_model = TokenResponse,
    summary        = "Refresh — re-issue a fresh token",
)
def refresh(
    current_user : User    = Depends(get_current_user),
    db           : Session = Depends(get_db),
):
    """
    Re-issue a fresh JWT token for the currently authenticated user.
    Call this before your token expires to stay logged in.
    """
    token = create_access_token(
        data          = {"sub": current_user.id, "role": current_user.role},
        expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    return TokenResponse(
        access_token = token,
        token_type   = "bearer",
        expires_in   = ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user         = UserResponse.model_validate(current_user),
    )