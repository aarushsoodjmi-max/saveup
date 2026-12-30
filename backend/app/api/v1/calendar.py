from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.core.exceptions import ValidationAppError
from app.core.timezones import get_zone, local_date
from app.models.transaction import Transaction
from app.models.user import User
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/calendar", tags=["Calendar"])

MAX_RANGE_DAYS = 400


class CalendarDay(BaseModel):
    date: date
    deposit_total: Decimal
    deposit_count: int


class CalendarResponse(BaseModel):
    timezone: str
    days: list[CalendarDay]


@router.get("", response_model=CalendarResponse)
def savings_calendar(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Days with deposits between two local dates (inclusive), with totals.
    Drives the heat-map. Days with no deposit are omitted.
    """
    if date_from > date_to:
        raise ValidationAppError("'from' must not be after 'to'")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise ValidationAppError(f"Range too large; ask for at most {MAX_RANGE_DAYS} days")

    tz_name = SettingsService(db).timezone_for(current_user.id)
    zone = get_zone(tz_name)
    start = datetime.combine(date_from, time.min, tzinfo=zone).astimezone(UTC)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)

    rows = db.execute(
        select(Transaction.created_at, Transaction.amount).where(
            Transaction.user_id == current_user.id,
            Transaction.transaction_type == "DEPOSIT",
            Transaction.status == "SUCCESS",
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
    ).all()

    totals: dict[date, Decimal] = defaultdict(Decimal)
    counts: dict[date, int] = defaultdict(int)
    for created_at, amount in rows:
        day = local_date(created_at, tz_name)
        totals[day] += amount
        counts[day] += 1
    return CalendarResponse(
        timezone=tz_name,
        days=[CalendarDay(date=d, deposit_total=totals[d], deposit_count=counts[d]) for d in sorted(totals)],
    )
