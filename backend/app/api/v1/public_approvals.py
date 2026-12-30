"""Hosted approval flow for emergency contacts (DEF-27).

No login: the signed link token plus the OTP texted to the contact are
the credentials. Everything here is throttled per client IP and per
request, and uses one generic error for every kind of bad link.
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.approval_links import parse_approval_token
from app.core.config import settings
from app.core.dependencies import get_db
from app.core.redis import get_redis
from app.schemas.withdrawal import (
    ApprovalResendResponse,
    ApprovalResult,
    ApprovalSummary,
    WithdrawalApproveRequest,
    WithdrawalRejectRequest,
)
from app.services.rate_limit_service import RateLimitService
from app.services.withdrawal_service import WithdrawalService

router = APIRouter(prefix="/public/approvals", tags=["Emergency Contact Approval"])


def _client_ip(request: Request) -> str:
    # Behind a proxy this must be the proxy's forwarded address; see Phase 6.
    return request.client.host if request.client else "unknown"


def _throttle(request: Request, redis_client, token: str, *, per_request: bool) -> None:
    limiter = RateLimitService(redis_client)
    limiter.hit(
        f"approval_ip:{_client_ip(request)}",
        limit=settings.approval_attempts_per_ip_per_hour,
        window_seconds=3600,
    )
    if per_request:
        # Keyed on the parsed id, so forged tokens cannot dodge the limit by
        # varying the signature, and unknown ids still consume the IP budget.
        request_id = parse_approval_token(token)
        if request_id is not None:
            limiter.hit(
                f"approval_req:{request_id}",
                limit=settings.approval_attempts_per_request_per_hour,
                window_seconds=3600,
            )


@router.get("/{token}", response_model=ApprovalSummary)
def get_approval(token: str, request: Request, db: Session = Depends(get_db), redis_client=Depends(get_redis)):
    _throttle(request, redis_client, token, per_request=False)
    return WithdrawalService(db).public_summary(token)


@router.post("/{token}/resend-code", response_model=ApprovalResendResponse)
def resend_code(token: str, request: Request, db: Session = Depends(get_db), redis_client=Depends(get_redis)):
    _throttle(request, redis_client, token, per_request=True)
    debug_otp = WithdrawalService(db).public_resend(token)
    return ApprovalResendResponse(message="A new code was sent to your phone", debug_otp=debug_otp)


@router.post("/{token}/approve", response_model=ApprovalResult)
def approve(
    token: str,
    payload: WithdrawalApproveRequest,
    request: Request,
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    _throttle(request, redis_client, token, per_request=True)
    result = WithdrawalService(db).approve_by_token(token, payload.otp)
    return ApprovalResult(status=result.status, message="Thank you. The withdrawal has been approved.")


@router.post("/{token}/reject", response_model=ApprovalResult)
def reject(
    token: str,
    payload: WithdrawalRejectRequest,
    request: Request,
    db: Session = Depends(get_db),
    redis_client=Depends(get_redis),
):
    _throttle(request, redis_client, token, per_request=True)
    result = WithdrawalService(db).reject_by_token(token, payload.otp, payload.rejection_reason)
    return ApprovalResult(status=result.status, message="Thank you. The withdrawal has been rejected.")
