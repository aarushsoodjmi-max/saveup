"""Keeps personal data and one-time secrets out of logs."""

import re

_APPROVAL_PATH = re.compile(r"(/(?:approve|public/approvals)/)[^/\s]+")


def mask_phone(phone: str) -> str:
    return "*" * max(len(phone) - 4, 0) + phone[-4:]


def redact_path(path: str) -> str:
    """Approval links are bearer credentials; never write the token down."""
    return _APPROVAL_PATH.sub(r"\1[redacted]", path)
