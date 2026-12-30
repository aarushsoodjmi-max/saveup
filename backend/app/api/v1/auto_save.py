from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.models.user import User
from app.schemas.auto_save import (
    AutoSaveCreateRequest,
    AutoSavePlanResponse,
    AutoSaveRunResponse,
    AutoSaveUpdateRequest,
)
from app.services.auto_save_service import AutoSaveService, upcoming
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/auto-save", tags=["Auto-save"])


def _present(service: AutoSaveService, db: Session, user: User, plan) -> AutoSavePlanResponse:
    response = AutoSavePlanResponse.model_validate(plan)
    if plan.status == "ACTIVE":
        response.upcoming = upcoming(plan, SettingsService(db).timezone_for(user.id))
    response.recent_runs = [AutoSaveRunResponse.model_validate(r) for r in service.recent_runs(plan.id)]
    return response


@router.post("", response_model=AutoSavePlanResponse, status_code=201)
def create_plan(payload: AutoSaveCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    service = AutoSaveService(db)
    return _present(service, db, current_user, service.create(current_user, payload))


@router.get("", response_model=list[AutoSavePlanResponse])
def list_plans(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    service = AutoSaveService(db)
    return [_present(service, db, current_user, p) for p in service.list_for_user(current_user)]


@router.get("/{plan_id}", response_model=AutoSavePlanResponse)
def get_plan(plan_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    service = AutoSaveService(db)
    return _present(service, db, current_user, service.get(current_user, plan_id))


@router.patch("/{plan_id}", response_model=AutoSavePlanResponse)
def update_plan(
    plan_id: UUID, payload: AutoSaveUpdateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    service = AutoSaveService(db)
    return _present(service, db, current_user, service.update(current_user, plan_id, payload))


@router.delete("/{plan_id}", status_code=204)
def cancel_plan(plan_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    AutoSaveService(db).cancel(current_user, plan_id)
    return None
