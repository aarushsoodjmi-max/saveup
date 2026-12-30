from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device


class DeviceRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, user_id: UUID, device_id: str) -> Device | None:
        stmt = select(Device).where(Device.user_id == user_id, Device.device_id == device_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def list_for_user(self, user_id: UUID) -> list[Device]:
        stmt = select(Device).where(Device.user_id == user_id).order_by(Device.last_seen_at.desc())
        return list(self.db.execute(stmt).scalars().all())

    def push_tokens_for_user(self, user_id: UUID) -> list[str]:
        stmt = select(Device.push_token).where(Device.user_id == user_id, Device.push_token.is_not(None))
        return [t for t in self.db.execute(stmt).scalars().all() if t]

    def delete(self, device: Device) -> None:
        self.db.delete(device)
        self.db.flush()
