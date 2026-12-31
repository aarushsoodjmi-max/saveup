"""Everything we hold about one person, for a data-access request."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import (
    AutoSavePlan,
    Device,
    EmergencyContact,
    Goal,
    Notification,
    PaymentOrder,
    Streak,
    Transaction,
    User,
    UserSettings,
    WithdrawalRequest,
)

# Secrets and internal security state are not "the person's data".
_HIDDEN = ("hash", "token", "otp", "signature", "secret", "totp", "idempotency")

_SECTIONS = {
    "goals": Goal,
    "transactions": Transaction,
    "payment_orders": PaymentOrder,
    "withdrawal_requests": WithdrawalRequest,
    "emergency_contacts": EmergencyContact,
    "auto_save_plans": AutoSavePlan,
    "notifications": Notification,
    "devices": Device,
    "streaks": Streak,
    "settings": UserSettings,
}


def _plain(value):
    if isinstance(value, datetime):
        return value.isoformat() + ("" if value.tzinfo else "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    return value


def _row(obj) -> dict:
    return {
        attr.key: _plain(getattr(obj, attr.key))
        for attr in inspect(obj).mapper.column_attrs
        if not any(word in attr.key for word in _HIDDEN)
    }


def export_user_data(db: Session, user: User) -> dict:
    data: dict = {"profile": _row(user)}
    for name, model in _SECTIONS.items():
        data[name] = [_row(o) for o in db.query(model).filter_by(user_id=user.id).all()]
    return data
