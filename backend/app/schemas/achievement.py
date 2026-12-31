from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.types import UTCDateTime


class AchievementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    title: str
    description: str | None
    badge_image: str | None
    metric: str
    required_value: Decimal


class UnlockedAchievementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    achievement: AchievementResponse
    unlocked_at: UTCDateTime


class StreakResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Computed on read: a streak that lapsed shows 0 immediately.
    current_streak: int
    best_streak: int
    last_saved_date: date | None = None
    weekly_streak: int = 0
    monthly_streak: int = 0
    # Alive, but nothing saved yet today: saving today keeps it going.
    at_risk: bool = False
