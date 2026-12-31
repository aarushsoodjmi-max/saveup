from datetime import timedelta
from uuid import UUID

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time_utils import utc_now
from app.models.admin_security import AdminApproval, AdminAuditLog
from app.models.user import User


def record(
    db: Session,
    request: Request,
    admin: User,
    action: str,
    target: object,
    *,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    """Stages an audit row. Call *before* the change is committed so the two
    are written in one transaction; if the action fails, neither is kept.
    """
    db.add(
        AdminAuditLog(
            actor_id=admin.id,
            action=action,
            target=str(target),
            before=before,
            after=after,
            ip_address=request.client.host if request.client else None,
            request_id=getattr(request.state, "request_id", None),
        )
    )


def propose(db: Session, request: Request, admin: User, action: str, target_id: UUID, payload: dict) -> AdminApproval:
    approval = AdminApproval(
        action=action,
        target_id=target_id,
        payload=payload,
        requested_by=admin.id,
        expires_at=utc_now() + timedelta(hours=settings.admin_approval_ttl_hours),
    )
    db.add(approval)
    record(db, request, admin, f"{action}.proposed", target_id, after=payload)
    db.commit()
    return approval
