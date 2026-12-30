from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.core.redis import get_redis
from app.models.user import User
from app.schemas.common import MessageResponse
from app.schemas.emergency_contact import (
    EmergencyContactCreateRequest,
    EmergencyContactResponse,
    VerifyContactRequest,
)
from app.services.emergency_contact_service import EmergencyContactService

router = APIRouter(prefix="/emergency-contacts", tags=["Emergency Contacts"])


def _response(contact, debug_otp: str | None = None) -> EmergencyContactResponse:
    response = EmergencyContactResponse.model_validate(contact)
    response.debug_otp = debug_otp
    return response


@router.post("", response_model=EmergencyContactResponse, status_code=201)
def create_emergency_contact(
    payload: EmergencyContactCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    """Adds a contact and texts it a verification code. The contact is not
    usable for withdrawals until verified *and* its activation delay passed.
    """
    contact, debug_otp = EmergencyContactService(db, redis_client).create(current_user, payload)
    return _response(contact, debug_otp)


@router.get("", response_model=list[EmergencyContactResponse])
def list_emergency_contacts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    return EmergencyContactService(db, redis_client).list_for_user(current_user)


@router.post("/{contact_id}/send-verification", response_model=MessageResponse)
def resend_contact_verification(
    contact_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    EmergencyContactService(db, redis_client).resend_verification(current_user, contact_id)
    return MessageResponse(message="Verification code sent to the contact")


@router.post("/{contact_id}/verify", response_model=EmergencyContactResponse)
def verify_emergency_contact(
    contact_id: UUID,
    payload: VerifyContactRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    return EmergencyContactService(db, redis_client).verify(current_user, contact_id, payload.otp)


@router.delete("/{contact_id}", status_code=204)
def delete_emergency_contact(
    contact_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    EmergencyContactService(db, redis_client).delete(current_user, contact_id)
    return None
