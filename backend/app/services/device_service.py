import logging
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.time_utils import utc_now
from app.models.device import Device
from app.models.user import User
from app.repositories.device_repository import DeviceRepository
from app.services.notification_service import NotificationService
from app.services.sms_provider import sms_provider

logger = logging.getLogger("saveup.devices")


class DeviceService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DeviceRepository(db)

    def register_login(self, user: User, *, device_id: str | None, device_name: str | None, platform: str | None) -> bool:
        """Records the device a sign-in came from. Returns True when it is a
        device this account has never used before *and* the account had other
        devices (so a first sign-in doesn't raise an alert).
        """
        if not device_id:
            return False
        had_devices = bool(self.repo.list_for_user(user.id))
        device = self.repo.get(user.id, device_id)
        is_new = device is None
        if device is None:
            device = Device(user_id=user.id, device_id=device_id, platform=platform or "ANDROID")
            self.db.add(device)
        device.device_name = device_name or device.device_name
        if platform:
            device.platform = platform
        device.last_seen_at = utc_now()
        self.db.flush()
        return is_new and had_devices

    def alert_new_device(self, user: User, device_name: str | None) -> None:
        label = device_name or "a new device"
        message = f"Your SaveUp account was just signed in on {label}. If this wasn't you, sign out all devices from Settings."
        NotificationService(self.db).notify(user_id=user.id, title="New device sign-in", message=message, type_="SYSTEM")
        try:
            sms_provider.send(user.phone_number, f"SaveUp: {message}")
        except Exception:
            logger.exception("Could not SMS the new-device alert")

    def upsert(self, user: User, device_id: str, *, device_name: str | None, platform: str, push_token: str | None) -> Device:
        device = self.repo.get(user.id, device_id)
        if device is None:
            device = Device(user_id=user.id, device_id=device_id)
            self.db.add(device)
        device.device_name = device_name
        device.platform = platform
        device.push_token = push_token
        device.last_seen_at = utc_now()
        self.db.commit()
        self.db.refresh(device)
        return device

    def delete(self, user: User, device_id: str) -> None:
        device = self.repo.get(user.id, device_id)
        if device is not None:
            self.repo.delete(device)
            self.db.commit()

    def list_for_user(self, user: User) -> list[Device]:
        return self.repo.list_for_user(user.id)

    def get_by_id(self, user: User, pk: UUID) -> Device | None:
        device = self.db.get(Device, pk)
        return device if device is not None and device.user_id == user.id else None
