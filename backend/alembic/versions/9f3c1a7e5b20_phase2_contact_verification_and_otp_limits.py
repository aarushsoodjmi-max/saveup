"""phase 2: contact verification, withdrawal OTP limits, request idempotency

Revision ID: 9f3c1a7e5b20
Revises: f2a3b4c5d6e7
Create Date: 2026-12-22 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '9f3c1a7e5b20'
down_revision: str | Sequence[str] | None = 'f2a3b4c5d6e7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('emergency_contacts', sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('emergency_contacts', sa.Column('activates_at', sa.DateTime(timezone=True), nullable=True))
    # Contacts that already exist were never verified, so they stay unusable
    # until verified; their activation delay is treated as already served.
    op.execute("UPDATE emergency_contacts SET activates_at = created_at")
    op.create_unique_constraint('uq_emergency_contacts_user_phone', 'emergency_contacts', ['user_id', 'phone_number'])

    op.add_column('withdrawal_requests', sa.Column('otp_resend_count', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('withdrawal_requests', sa.Column('otp_last_sent_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('withdrawal_requests', sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('withdrawal_requests', sa.Column('idempotency_key', sa.String(length=128), nullable=True))
    op.create_unique_constraint('uq_withdrawal_requests_idempotency_key', 'withdrawal_requests', ['idempotency_key'])


def downgrade() -> None:
    # The unique constraints are backed by indexes that MySQL also needs for
    # the foreign keys, so drop the constraint and column together.
    op.drop_constraint('uq_withdrawal_requests_idempotency_key', 'withdrawal_requests', type_='unique')
    op.drop_column('withdrawal_requests', 'idempotency_key')
    op.drop_column('withdrawal_requests', 'locked_at')
    op.drop_column('withdrawal_requests', 'otp_last_sent_at')
    op.drop_column('withdrawal_requests', 'otp_resend_count')

    op.drop_constraint('uq_emergency_contacts_user_phone', 'emergency_contacts', type_='unique')
    op.drop_column('emergency_contacts', 'activates_at')
    op.drop_column('emergency_contacts', 'verified_at')
