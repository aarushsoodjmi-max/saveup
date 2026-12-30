from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings
from app.services.lock_rules import COPY_VERSION, lock_rules

router = APIRouter(prefix="/meta", tags=["Meta"])


class AppConfig(BaseModel):
    money_mode: str
    # True while balances are simulated. Every client must show `practice_label` wherever it shows an amount.
    practice_mode: bool
    practice_label: str
    currency: str


@router.get("/app-config", response_model=AppConfig)
def get_app_config():
    """Public: the one source of truth for whether money here is real (decision D1),
    for the app, the website and store tooling.
    """
    return AppConfig(
        money_mode=settings.money_mode,
        practice_mode=settings.money_mode == "simulated",
        practice_label=settings.practice_mode_label,
        currency="INR",
    )


class LockRule(BaseModel):
    lock_type: str
    title: str
    summary: str
    details: list[str]
    requires_emergency_contact: bool
    cooldown_hours: float


class LockRulesResponse(BaseModel):
    copy_version: str
    rules: list[LockRule]


@router.get("/lock-rules", response_model=LockRulesResponse)
def get_lock_rules():
    """Plain-language description of each lock type, built from the live
    enforcement settings. Public: the sign-up screens need it too.
    """
    return LockRulesResponse(copy_version=COPY_VERSION, rules=[LockRule(**rule) for rule in lock_rules()])
