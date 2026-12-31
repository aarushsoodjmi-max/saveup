from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.admin_auth import require_admin_session
from app.core.config import settings
from app.core.dependencies import Pagination, get_db, get_pagination, require_admin
from app.core.exceptions import ConflictError, NotFoundError
from app.jobs.definitions import JOBS
from app.jobs.runner import job_health
from app.models.achievement import Achievement, UserAchievement
from app.models.user import User
from app.repositories.achievement_repository import AchievementRepository
from app.schemas.admin import (
    AchievementAdminRequest,
    AchievementAdminResponse,
    AchievementAdminUpdate,
    AdminUserResponse,
    AdminWithdrawalRejectRequest,
    DashboardSummaryResponse,
    JobHealthResponse,
    KYCUpdateRequest,
    ReconciliationExceptionResponse,
    ReconciliationRunResponse,
    ReviewFlagResponse,
)
from app.schemas.common import PaginatedResponse, build_pagination_meta
from app.schemas.ledger import TransactionResponse
from app.schemas.withdrawal import WithdrawalResponse
from app.services import admin_audit
from app.services.admin_service import AdminService
from app.services.fraud_service import FraudService
from app.services.reconciliation_service import ReconciliationService
from app.services.withdrawal_service import WithdrawalService

router = APIRouter(prefix="/admin", tags=["Admin"], dependencies=[Depends(require_admin_session)])


@router.get("/users", response_model=PaginatedResponse[AdminUserResponse])
def list_users(
    search: str | None = None,
    db: Session = Depends(get_db),
    pagination: Pagination = Depends(get_pagination),
):
    users, total = AdminService(db).list_users(offset=pagination.offset, limit=pagination.limit, search=search)
    return PaginatedResponse(
        items=users,
        meta=build_pagination_meta(page=pagination.page, limit=pagination.limit, total=total),
    )


@router.patch("/users/{user_id}/kyc")
def update_kyc_status(
    user_id: UUID,
    payload: KYCUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundError("User not found")
    if settings.four_eyes_enforced:
        approval = admin_audit.propose(
            db, request, admin, "kyc.update", user_id, {"kyc_status": str(payload.kyc_status)}
        )
        return _pending_response(approval.id)
    admin_audit.record(
        db, request, admin, "kyc.update", user_id,
        before={"kyc_status": target.kyc_status}, after={"kyc_status": str(payload.kyc_status)},
    )
    user = AdminService(db).update_kyc_status(user_id, payload.kyc_status)
    return {"id": str(user.id), "kyc_status": user.kyc_status}


@router.patch("/users/{user_id}/active")
def set_user_active_status(
    user_id: UUID,
    is_active: bool,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundError("User not found")
    admin_audit.record(
        db, request, admin, "user.active", user_id,
        before={"is_active": target.is_active}, after={"is_active": is_active},
    )
    user = AdminService(db).set_active_status(user_id, is_active)
    return {"id": str(user.id), "is_active": user.is_active}


@router.get("/dashboard", response_model=DashboardSummaryResponse)
def dashboard_summary(db: Session = Depends(get_db)):
    return AdminService(db).dashboard_summary()


@router.get("/transactions", response_model=PaginatedResponse[TransactionResponse])
def search_transactions(
    user_id: UUID | None = None,
    goal_id: UUID | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    pagination: Pagination = Depends(get_pagination),
):
    items, total = AdminService(db).search_transactions(
        offset=pagination.offset,
        limit=pagination.limit,
        user_id=user_id,
        goal_id=goal_id,
        transaction_type=transaction_type,
        status=status,
    )
    return PaginatedResponse(
        items=items,
        meta=build_pagination_meta(page=pagination.page, limit=pagination.limit, total=total),
    )


@router.get("/withdrawals", response_model=PaginatedResponse[WithdrawalResponse])
def list_pending_withdrawals(db: Session = Depends(get_db), pagination: Pagination = Depends(get_pagination)):
    items, total = AdminService(db).list_pending_withdrawals(offset=pagination.offset, limit=pagination.limit)
    return PaginatedResponse(
        items=items,
        meta=build_pagination_meta(page=pagination.page, limit=pagination.limit, total=total),
    )


@router.post("/withdrawals/{request_id}/approve", response_model=WithdrawalResponse)
def admin_approve_withdrawal(
    request_id: UUID, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    if settings.four_eyes_enforced:
        approval = admin_audit.propose(db, request, admin, "withdrawal.approve", request_id, {})
        return _pending_response(approval.id)
    admin_audit.record(db, request, admin, "withdrawal.approve", request_id)
    return WithdrawalService(db).admin_approve_withdrawal(request_id)


@router.post("/withdrawals/{request_id}/reject", response_model=WithdrawalResponse)
def admin_reject_withdrawal(
    request_id: UUID,
    payload: AdminWithdrawalRejectRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    admin_audit.record(
        db, request, admin, "withdrawal.reject", request_id, after={"reason": payload.rejection_reason}
    )
    return WithdrawalService(db).admin_reject_withdrawal(request_id, payload.rejection_reason)


def _pending_response(approval_id: UUID) -> JSONResponse:
    return JSONResponse(status_code=202, content={"status": "PENDING_APPROVAL", "approval_id": str(approval_id)})


# --- achievements catalogue ---------------------------------------------------------


@router.get("/achievements", response_model=list[AchievementAdminResponse])
def admin_list_achievements(db: Session = Depends(get_db)):
    return AchievementRepository(db).list_all()


@router.post("/achievements", response_model=AchievementAdminResponse, status_code=201)
def admin_create_achievement(
    payload: AchievementAdminRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    repo = AchievementRepository(db)
    if repo.get_by_code(payload.code) is not None:
        raise ConflictError("An achievement with this code already exists")
    achievement = Achievement(**payload.model_dump())
    db.add(achievement)
    admin_audit.record(db, request, admin, "achievement.create", payload.code, after=payload.model_dump(mode="json"))
    db.commit()
    db.refresh(achievement)
    return achievement


@router.patch("/achievements/{achievement_id}", response_model=AchievementAdminResponse)
def admin_update_achievement(
    achievement_id: UUID,
    payload: AchievementAdminUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Wording and threshold only; the code and metric are what users' unlocks refer to."""
    achievement = db.get(Achievement, achievement_id)
    if achievement is None:
        raise NotFoundError("Achievement not found")
    admin_audit.record(
        db, request, admin, "achievement.update", achievement_id,
        after=payload.model_dump(mode="json", exclude_unset=True),
    )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(achievement, field, value)
    db.commit()
    db.refresh(achievement)
    return achievement


@router.delete("/achievements/{achievement_id}", status_code=204)
def admin_delete_achievement(
    achievement_id: UUID, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    achievement = db.get(Achievement, achievement_id)
    if achievement is None:
        raise NotFoundError("Achievement not found")
    db.query(UserAchievement).filter(UserAchievement.achievement_id == achievement_id).delete()
    admin_audit.record(db, request, admin, "achievement.delete", achievement_id)
    db.delete(achievement)
    db.commit()
    return None


# --- background jobs ----------------------------------------------------------------


@router.get("/jobs", response_model=list[JobHealthResponse])
def admin_job_health(db: Session = Depends(get_db)):
    """Last success/failure and lag per background job; ``is_late`` is the alert signal."""
    return job_health(db, JOBS)


# --- reconciliation & review queue -------------------------------------------------------


class ResolveRequest(BaseModel):
    note: str = Field(min_length=3, max_length=500)


@router.get("/reconciliation/runs", response_model=list[ReconciliationRunResponse])
def admin_reconciliation_runs(db: Session = Depends(get_db)):
    return ReconciliationService(db).list_runs()


@router.get("/reconciliation/exceptions", response_model=list[ReconciliationExceptionResponse])
def admin_reconciliation_exceptions(status: str | None = "OPEN", db: Session = Depends(get_db)):
    """Differences between the provider's records and ours that nobody has resolved yet."""
    return ReconciliationService(db).list_exceptions(status)


@router.post("/reconciliation/exceptions/{exception_id}/resolve", response_model=ReconciliationExceptionResponse)
def admin_resolve_exception(
    exception_id: UUID, payload: ResolveRequest, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    admin_audit.record(db, request, admin, "reconciliation.resolve", exception_id, after={"note": payload.note})
    return ReconciliationService(db).resolve(exception_id, admin_id=admin.id, note=payload.note)


@router.get("/review-flags", response_model=list[ReviewFlagResponse])
def admin_review_flags(status: str | None = "OPEN", db: Session = Depends(get_db)):
    return FraudService(db).list_flags(status)


@router.post("/review-flags/{flag_id}/clear", response_model=ReviewFlagResponse)
def admin_clear_flag(flag_id: UUID, payload: ResolveRequest, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    admin_audit.record(db, request, admin, "review_flag.clear", flag_id, after={"note": payload.note})
    return FraudService(db).resolve(flag_id, admin_id=admin.id, decision="CLEARED", note=payload.note)


@router.post("/review-flags/{flag_id}/block", response_model=ReviewFlagResponse)
def admin_block_flag(flag_id: UUID, payload: ResolveRequest, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    admin_audit.record(db, request, admin, "review_flag.block", flag_id, after={"note": payload.note})
    return FraudService(db).resolve(flag_id, admin_id=admin.id, decision="BLOCKED", note=payload.note)
