"""phase 5: admin second factor, audit log, four-eyes approvals

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.uuid_type import UUIDType

revision: str = "e6f7a8b9c0d1"
down_revision: str | Sequence[str] | None = "d5e6f7a8b9c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_version", sa.Integer(), server_default="0", nullable=False))
    op.create_table(
        "admin_audit_log",
        sa.Column("id", UUIDType(length=16), nullable=False),
        sa.Column("actor_id", UUIDType(length=16), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("target", sa.String(80), nullable=False),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("request_id", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_admin_audit_log_actor_id", "admin_audit_log", ["actor_id"])
    op.create_index("ix_admin_audit_log_created_at", "admin_audit_log", ["created_at"])
    op.create_table(
        "admin_approvals",
        sa.Column("id", UUIDType(length=16), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("target_id", UUIDType(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("requested_by", UUIDType(length=16), nullable=False),
        sa.Column("decided_by", UUIDType(length=16), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_admin_approvals_status", "admin_approvals", ["status"])


def downgrade() -> None:
    op.drop_table("admin_approvals")
    op.drop_table("admin_audit_log")
    op.drop_column("users", "totp_version")
