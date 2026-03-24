"""
routers/deps.py — Shared FastAPI dependencies for all MECCO WMS routers.

Provides:
  get_current_user   → any authenticated user
  require_admin      → Admin role only
  require_manager    → Admin or Manager
  require_keeper     → Admin or Store Keeper
  get_client_ip      → client IP for audit logs
"""

from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from database import get_db
from models import User, UserRole
import crud

# ── JWT settings (move to .env in production) ────────────────────────────────
SECRET_KEY      = "MECCO_WMS_CHANGE_THIS_IN_PRODUCTION"   # ← change this!
ALGORITHM       = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480                           # 8 hours

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


# ── Token helpers ─────────────────────────────────────────────────────────────
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire    = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


# ── Dependencies ──────────────────────────────────────────────────────────────
def get_current_user(
    token: str    = Depends(oauth2_scheme),
    db: Session   = Depends(get_db),
) -> User:
    """Decode JWT and return the active User. Raises 401 on failure."""
    credentials_exception = HTTPException(
        status_code = status.HTTP_401_UNAUTHORIZED,
        detail      = "Could not validate credentials.",
        headers     = {"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = crud.user.get(db, user_id)
    if not user or not user.is_active:
        raise credentials_exception
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Only Admin users may proceed."""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail      = "Admin access required.",
        )
    return current_user


def require_manager(current_user: User = Depends(get_current_user)) -> User:
    """Admin or Manager users may proceed."""
    if current_user.role not in (UserRole.ADMIN, UserRole.MANAGER):
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail      = "Manager or Admin access required.",
        )
    return current_user


def require_keeper(current_user: User = Depends(get_current_user)) -> User:
    """Admin or Store Keeper users may proceed."""
    if current_user.role not in (UserRole.ADMIN, UserRole.STORE_KEEPER):
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail      = "Store Keeper or Admin access required.",
        )
    return current_user


def get_client_ip(request: Request) -> Optional[str]:
    """Extract the client IP address from the incoming request."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None