"""What each lock type means, as enforced. The mobile app shows this text
instead of its own, so the copy can never disagree with the rules the
server applies (DEF-28/29). The numbers come from the same settings the
enforcement uses.

COPY_VERSION is bumped whenever the wording changes. The wording is a
**draft pending legal review**: it describes behaviour, it is not advice.
"""

from app.core.config import settings

COPY_VERSION = "2026-12-draft-1"


def _hours(value: float) -> str:
    return f"{value:g} hour{'s' if value != 1 else ''}"


def lock_rules() -> list[dict]:
    medium, hard = settings.medium_lock_cooldown_hours, settings.hard_lock_cooldown_hours
    return [
        {
            "lock_type": "EASY",
            "title": "Easy lock",
            "summary": "Take your money out whenever you like.",
            "details": ["You can withdraw any amount at any time.", "Best for goals where flexibility matters more than discipline."],
            "requires_emergency_contact": False,
            "cooldown_hours": 0,
        },
        {
            "lock_type": "MEDIUM",
            "title": "Medium lock",
            "summary": "Withdrawals need your emergency contact's approval, then a short wait.",
            "details": [
                "To withdraw early you request it and give a reason.",
                "Your verified emergency contact must approve it.",
                f"After approval there is a {_hours(medium)} cooling-off period before the money is released.",
                "Once the goal is reached you can release the full amount without any of this.",
            ],
            "requires_emergency_contact": True,
            "cooldown_hours": medium,
        },
        {
            "lock_type": "HARD",
            "title": "Hard lock",
            "summary": "The strictest lock: approval plus a long cooling-off period.",
            "details": [
                "To withdraw early you request it and give a reason.",
                "Your verified emergency contact must approve it.",
                f"After approval there is a {_hours(hard)} cooling-off period, and it cannot be cancelled once approved.",
                "Once the goal is reached you can release the full amount without any of this.",
            ],
            "requires_emergency_contact": True,
            "cooldown_hours": hard,
        },
    ]
