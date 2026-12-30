from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, SmallInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType


class GoalMilestone(Base):
    """A 25/50/75/100 % threshold a goal has reached. The unique constraint
    is what makes a milestone fire exactly once.
    """

    __tablename__ = "goal_milestones"
    __table_args__ = (UniqueConstraint("goal_id", "threshold", name="uq_goal_milestones_goal_threshold"),)

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    goal_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("goals.id", ondelete="CASCADE"), index=True, nullable=False)
    threshold: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    reached_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
