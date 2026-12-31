"""Out-of-band admin bootstrap. There is deliberately no API for this.

    python -m app.admin_cli create-admin +919876543210 --name "Asha"
    python -m app.admin_cli enroll-totp +919876543210
"""

import argparse
import sys

from app.core.database import SessionLocal
from app.core.enums import Role
from app.models.admin_security import AdminAuditLog
from app.repositories.user_repository import UserRepository
from app.schemas.auth import normalize_phone
from app.services import totp


def main(argv: list[str] | None = None, session_factory=SessionLocal) -> int:
    parser = argparse.ArgumentParser(prog="app.admin_cli")
    parser.add_argument("command", choices=["create-admin", "enroll-totp"])
    parser.add_argument("phone")
    parser.add_argument("--name", default="Administrator")
    args = parser.parse_args(argv)
    phone = normalize_phone(args.phone)

    with session_factory() as db:
        repo = UserRepository(db)
        user = repo.get_by_phone(phone)
        if args.command == "create-admin":
            if user is None:
                user = repo.create(phone_number=phone, name=args.name)
            user.role = Role.ADMIN.value
        elif user is None or user.role != Role.ADMIN.value:
            print("No admin with that number", file=sys.stderr)
            return 1
        else:
            user.totp_version += 1  # any previous authenticator stops working
        db.flush()
        db.add(AdminAuditLog(actor_id=user.id, action=f"cli.{args.command}", target=str(user.id)))
        db.commit()
        if args.command == "enroll-totp":
            secret = totp.base32_secret(totp.secret_for(user.id, user.totp_version))
            print(f"otpauth://totp/SaveUp:{user.id}?secret={secret}&issuer=SaveUp")
        else:
            print(f"Admin ready: {user.id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
