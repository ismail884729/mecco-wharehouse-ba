from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from models import User
from routers.deps import require_admin, require_manager, get_current_user
from schemas import (
    EmailAlertSettingCreate, EmailAlertSettingUpdate, EmailAlertSettingResponse,
)

router = APIRouter()


@router.post("/",
             response_model=EmailAlertSettingResponse,
             status_code=status.HTTP_201_CREATED,
             summary="Create email alert setting — Admin/Manager")
def create_setting(
    payload: EmailAlertSettingCreate,
    db: Session = Depends(get_db),
    _ : User = Depends(require_manager),
):
    s = crud.alert_settings.create(db, payload, actor_id=None)
    db.commit()
    db.refresh(s)
    return s


@router.get("/",
            response_model=List[EmailAlertSettingResponse],
            summary="List email alert settings")
def list_settings(
    db: Session = Depends(get_db),
    _ : User = Depends(get_current_user),
):
    return crud.alert_settings.list(db)


@router.patch("/{setting_id}", response_model=EmailAlertSettingResponse)
def update_setting(
    setting_id: str,
    payload: EmailAlertSettingUpdate,
    db: Session = Depends(get_db),
    _ : User = Depends(require_manager),
):
    s = crud.alert_settings.update(db, setting_id, payload, actor_id=None)
    if not s:
        raise HTTPException(status_code=404, detail="Setting not found.")
    db.commit()
    db.refresh(s)
    return s


@router.delete("/{setting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_setting(
    setting_id: str,
    db: Session = Depends(get_db),
    _ : User = Depends(require_admin),
):
    s = crud.alert_settings.delete(db, setting_id, actor_id=None)
    if not s:
        raise HTTPException(status_code=404, detail="Setting not found.")
    db.commit()
