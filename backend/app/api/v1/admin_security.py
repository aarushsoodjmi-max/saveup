"""Second factor, audit trail and four-eyes approvals for admins."""

from uuid import UUID

import redis
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.admin_auth import mfa_session_key, require_admin_network, require_admin_session
from app.core.config import settings
from app.core.dependencies import Pagination, get_db, get_pagination
from app.core.exceptions import ConflictError, ForbiddenError, InvalidOTPError, NotFoundError
from app.core.redis import get_redis
from app.core.time_utils import utc_now
from app.models.admin_security import AdminApproval, AdminAuditLog
from app.models.user import User
from app.schemas.common import MessageResponse, PaginatedResponse, build_pagination_meta
from app.schemas.types import UTCDateTime
from app.services import admin_audit, totp
from app.services.admin_service import AdminService
from app.services.rate_limit_service import RateLimitService
from app.services.withdrawal_service import WithdrawalService

router = APIRouter(prefix="/admin", tags=["Admin security"])


class TOTPRequest(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class AuditEntry(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    actor_id: UUID
    action: str
    target: str
    before: dict | None
    after: dict | None
    ip_address: str | None
    request_id: str | None
    created_at: UTCDateTime


class ApprovalResponse(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    action: str
    target_id: UUID
    payload: dict
    requested_by: UUID
    decided_by: UUID | None
    status: str
    expires_at: UTCDateTime
    created_at: UTCDateTime


@router.post("/mfa/verify", response_model=MessageResponse)
def verify_mfa(
    payload: TOTPRequest,
    request: Request,
    admin: User = Depends(require_admin_network),
    redis_client: redis.Redis = Depends(get_redis),
):
    RateLimitService(redis_client).hit(f"admin_mfa_try:{admin.id}", limit=5, window_seconds=300)
    counter = None
    if admin.totp_version > 0:
        counter = totp.matching_counter(totp.secret_for(admin.id, admin.totp_version), payload.code)
    # Each code works once.
    if counter is None or not redis_client.set(f"admin_totp_used:{admin.id}:{counter}", 1, nx=True, ex=120):
        raise InvalidOTPError("That code is not valid")
    redis_client.set(mfa_session_key(request, admin), 1, ex=settings.admin_mfa_session_minutes * 60)
    return MessageResponse(message="Second factor verified")


@router.get("/audit-log", response_model=PaginatedResponse[AuditEntry])
def audit_log(
    _: User = Depends(require_admin_session),
    db: Session = Depends(get_db),
    pagination: Pagination = Depends(get_pagination),
):
    query = db.query(AdminAuditLog)
    total = query.count()
    items = query.order_by(AdminAuditLog.created_at.desc()).offset(pagination.offset).limit(pagination.limit).all()
    return PaginatedResponse(
        items=items, meta=build_pagination_meta(page=pagination.page, limit=pagination.limit, total=total)
    )


@router.get("/approvals", response_model=list[ApprovalResponse])
def list_approvals(_: User = Depends(require_admin_session), db: Session = Depends(get_db)):
    return (
        db.query(AdminApproval)
        .filter(AdminApproval.status == "PENDING", AdminApproval.expires_at > utc_now())
        .order_by(AdminApproval.created_at)
        .limit(100)
        .all()
    )


def _pending(db: Session, approval_id: UUID) -> AdminApproval:
    approval = db.query(AdminApproval).filter(AdminApproval.id == approval_id).with_for_update().first()
    if approval is None:
        raise NotFoundError("Approval not found")
    expires = approval.expires_at.replace(tzinfo=utc_now().tzinfo)
    if approval.status != "PENDING" or expires <= utc_now():
        raise ConflictError("This approval is no longer pending")
    return approval


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalResponse)
def approve(
    approval_id: UUID,
    request: Request,
    admin: User = Depends(require_admin_session),
    db: Session = Depends(get_db),
):
    approval = _pending(db, approval_id)
    if approval.requested_by == admin.id:
        raise ForbiddenError("A second admin must approve this", error_code="SECOND_ADMIN_REQUIRED")
    approval.status, approval.decided_by = "APPROVED", admin.id
    admin_audit.record(db, request, admin, f"{approval.action}.approved", approval.target_id, after=approval.payload)
    db.flush()
    # The services below commit, taking the decision and audit row with them.
    if approval.action == "kyc.update":
        AdminService(db).update_kyc_status(approval.target_id, approval.payload["kyc_status"])
    elif approval.action == "withdrawal.approve":
        WithdrawalService(db).admin_approve_withdrawal(approval.target_id)
    else:
        raise ConflictError("Unknown action")
    return approval


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalResponse)
def reject(
    approval_id: UUID,
    request: Request,
    admin: User = Depends(require_admin_session),
    db: Session = Depends(get_db),
):
    approval = _pending(db, approval_id)
    approval.status, approval.decided_by = "REJECTED", admin.id
    admin_audit.record(db, request, admin, f"{approval.action}.rejected", approval.target_id, after=approval.payload)
    db.commit()
    return approval
