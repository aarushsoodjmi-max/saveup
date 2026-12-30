"""Push notification provider abstraction (mock).

Real push delivery (FCM/APNs) would implement the same interface.
Every push is also persisted via ``NotificationService`` so the mobile
app always has an in-app notification feed even if a push is missed.
"""

import logging
from abc import ABC, abstractmethod

logger = logging.getLogger("saveup.push")


class PushProvider(ABC):
    @abstractmethod
    def send(
        self,
        user_id: str,
        title: str,
        body: str,
        *,
        tokens: list[str] | None = None,
        data: dict[str, str] | None = None,
    ) -> bool:
        """Deliver to the person's registered device ``tokens``.

        ``data`` carries the deep link so a tap opens the right screen.
        A real provider (FCM/APNs) implements this; it needs a Firebase
        project and service-account credentials that this repo does not have.
        """


class MockPushProvider(PushProvider):
    def send(
        self,
        user_id: str,
        title: str,
        body: str,
        *,
        tokens: list[str] | None = None,
        data: dict[str, str] | None = None,
    ) -> bool:
        logger.info(
            "[MOCK PUSH] user=%s devices=%s title=%s body=%s data=%s",
            user_id,
            len(tokens or []),
            title,
            body,
            data,
        )
        return True


push_provider: PushProvider = MockPushProvider()
