from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user, get_db
from app.core.redis import get_redis
from app.models.user import User
from app.schemas.account import (
    DeleteAccountRequest,
    DeletionStatus,
    DeviceResponse,
    DeviceUpsertRequest,
    PhoneChangeConfirm,
    PhoneChangeRequest,
    PhoneChangeSent,
    SessionResponse,
)
from app.schemas.common import MessageResponse
from app.schemas.user import UserProfile
from app.services.account_service import AccountService
from app.services.device_service import DeviceService
from app.services.export_service import export_user_data

router = APIRouter(tags=["Account"])


def _debug(value: str | None) -> str | None:
    return value if (settings.otp_debug_expose and not settings.is_production) else None


# --- deletion ---------------------------------------------------------------------


@router.post("/account/deletion", response_model=DeletionStatus)
def request_account_deletion(
    payload: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    """Schedules deletion after a cooling-off period. Needs a code sent by
    ``POST /auth/send-otp`` to your own number. Blocked while you hold money
    or have an open withdrawal.
    """
    user = AccountService(db, redis_client).request_deletion(current_user, payload.otp)
    return DeletionStatus.model_validate(user, from_attributes=True)


@router.get("/account/deletion", response_model=DeletionStatus)
def get_account_deletion(current_user: User = Depends(get_current_user)):
    return DeletionStatus.model_validate(current_user, from_attributes=True)


@router.delete("/account/deletion", response_model=DeletionStatus)
def cancel_account_deletion(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db), redis_client=Depends(get_redis)
):
    user = AccountService(db, redis_client).cancel_deletion(current_user)
    return DeletionStatus.model_validate(user, from_attributes=True)


# --- phone change -------------------------------------------------------------------


@router.post("/users/me/phone/request", response_model=PhoneChangeSent)
def request_phone_change(
    payload: PhoneChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    old_otp, new_otp = AccountService(db, redis_client).request_phone_change(current_user, payload.new_phone_number)
    return PhoneChangeSent(
        message="Codes sent to your current number and the new number",
        debug_old_otp=_debug(old_otp),
        debug_new_otp=_debug(new_otp),
    )


@router.post("/users/me/phone/confirm", response_model=UserProfile)
def confirm_phone_change(
    payload: PhoneChangeConfirm,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    return AccountService(db, redis_client).confirm_phone_change(
        current_user, payload.new_phone_number, payload.old_otp, payload.new_otp
    )


# --- sessions and devices -----------------------------------------------------------


@router.get("/auth/sessions", response_model=list[SessionResponse])
def list_sessions(current_user: User = Depends(get_current_user), db: Session = Depends(get_db), redis_client=Depends(get_redis)):
    return AccountService(db, redis_client).list_sessions(current_user)


@router.delete("/auth/sessions/{session_id}", status_code=204)
def revoke_session(
    session_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db), redis_client=Depends(get_redis)
):
    AccountService(db, redis_client).revoke_session(current_user, session_id)
    return None


@router.post("/auth/logout-all", response_model=MessageResponse)
def logout_all(current_user: User = Depends(get_current_user), db: Session = Depends(get_db), redis_client=Depends(get_redis)):
    count = AccountService(db, redis_client).logout_all(current_user)
    return MessageResponse(message=f"Signed out of {count} session(s)")


def _device(device) -> DeviceResponse:
    response = DeviceResponse.model_validate(device)
    response.has_push_token = bool(device.push_token)
    return response


@router.get("/devices", response_model=list[DeviceResponse])
def list_devices(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [_device(d) for d in DeviceService(db).list_for_user(current_user)]


@router.put("/devices/{device_id}", response_model=DeviceResponse)
def register_device(
    device_id: str,
    payload: DeviceUpsertRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register/refresh this device and its push token (call after login and
    whenever the push token rotates).
    """
    if not (8 <= len(device_id) <= 64) or not all(c.isalnum() or c in "_.:-" for c in device_id):
        from app.core.exceptions import ValidationAppError

        raise ValidationAppError("device_id must be 8-64 characters of A-Z a-z 0-9 _ . : -")
    return _device(
        DeviceService(db).upsert(
            current_user, device_id, device_name=payload.device_name, platform=payload.platform, push_token=payload.push_token
        )
    )


@router.delete("/devices/{device_id}", status_code=204)
def remove_device(device_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    DeviceService(db).delete(current_user, device_id)
    return None


# --- data access ------------------------------------------------------------------


@router.get("/account/export")
def export_my_data(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Everything held about the signed-in person (DPDP access request)."""
    return export_user_data(db, current_user)
