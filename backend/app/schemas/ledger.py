from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.types import UTCDateTime


class AmountRequest(BaseModel):
    """Minimal body for goal-scoped endpoints where the goal id is
    already in the URL path.
    """

    amount: Decimal = Field(gt=0, decimal_places=2)


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    goal_id: UUID
    transaction_type: str
    amount: Decimal
    status: str
    balance_after: Decimal | None
    reference_type: str | None
    reference_id: UUID | None
    idempotency_key: str | None
    created_at: UTCDateTime
    updated_at: UTCDateTime
