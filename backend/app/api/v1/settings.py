from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.models.user import User
from app.schemas.settings import SettingsResponse, SettingsUpdateRequest
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/settings", tags=["Settings"])


@router.get("", response_model=SettingsResponse)
def get_settings(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return SettingsService(db).get(current_user.id)


@router.put("", response_model=SettingsResponse)
def update_settings(
    payload: SettingsUpdateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return SettingsService(db).update(current_user.id, payload)
