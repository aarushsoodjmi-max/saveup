from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.types import UTCDateTime


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    message: str
    type: str
    is_read: bool
    deep_link: str | None = None
    created_at: UTCDateTime


class UnreadCountResponse(BaseModel):
    unread_count: int
