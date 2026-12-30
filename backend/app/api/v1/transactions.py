import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.dependencies import Pagination, get_current_user, get_db, get_pagination
from app.core.enums import TransactionStatus, TransactionType
from app.core.exceptions import ValidationAppError
from app.core.timezones import get_zone, to_local
from app.models.user import User
from app.schemas.common import PaginatedResponse, build_pagination_meta
from app.schemas.ledger import TransactionResponse
from app.services.ledger_service import LedgerService
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/transactions", tags=["Transactions"])

MAX_EXPORT_ROWS = 10_000


def _day_bounds(start: date | None, end: date | None, tz_name: str) -> tuple[datetime | None, datetime | None]:
    """Inclusive local dates -> UTC [from, before) so "today" means the person's today."""
    zone = get_zone(tz_name)
    created_from = datetime.combine(start, time.min, tzinfo=zone).astimezone(UTC) if start else None
    created_before = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC) if end else None
    if created_from and created_before and created_from >= created_before:
        raise ValidationAppError("date_from must not be after date_to")
    return created_from, created_before


@router.get("", response_model=PaginatedResponse[TransactionResponse])
def list_transactions(
    goal_id: UUID | None = None,
    transaction_type: TransactionType | None = None,
    status: TransactionStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    pagination: Pagination = Depends(get_pagination),
):
    created_from, created_before = _day_bounds(date_from, date_to, SettingsService(db).timezone_for(current_user.id))
    transactions, total = LedgerService(db).list_for_user(
        current_user,
        offset=pagination.offset,
        limit=pagination.limit,
        goal_id=goal_id,
        transaction_type=transaction_type.value if transaction_type else None,
        status=status.value if status else None,
        created_from=created_from,
        created_before=created_before,
    )
    return PaginatedResponse(
        items=transactions,
        meta=build_pagination_meta(page=pagination.page, limit=pagination.limit, total=total),
    )


def _csv_safe(value: str) -> str:
    """Stops spreadsheet formula injection from user-controlled text."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@router.get("/export.csv")
def export_transactions(
    goal_id: UUID | None = None,
    transaction_type: TransactionType | None = None,
    status: TransactionStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A statement of the person's transactions as CSV (dates in their timezone)."""
    tz_name = SettingsService(db).timezone_for(current_user.id)
    created_from, created_before = _day_bounds(date_from, date_to, tz_name)
    transactions, total = LedgerService(db).list_for_user(
        current_user,
        offset=0,
        limit=MAX_EXPORT_ROWS,
        goal_id=goal_id,
        transaction_type=transaction_type.value if transaction_type else None,
        status=status.value if status else None,
        created_from=created_from,
        created_before=created_before,
    )
    if total > MAX_EXPORT_ROWS:
        raise ValidationAppError(
            f"That is {total} transactions; narrow the date range to {MAX_EXPORT_ROWS} or fewer", error_code="EXPORT_TOO_LARGE"
        )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date_time", "type", "status", "amount_inr", "balance_after_inr", "goal_id", "reference", "transaction_id"])
    for t in transactions:
        writer.writerow(
            [
                to_local(t.created_at, tz_name).strftime("%Y-%m-%d %H:%M:%S"),
                t.transaction_type,
                t.status,
                f"{t.amount:.2f}",
                "" if t.balance_after is None else f"{t.balance_after:.2f}",
                str(t.goal_id),
                _csv_safe(t.reference_type or ""),
                str(t.id),
            ]
        )
    return Response(
        content=out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="saveup-statement.csv"'},
    )


@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction(
    transaction_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return LedgerService(db).get_transaction_for_user(transaction_id, current_user)
