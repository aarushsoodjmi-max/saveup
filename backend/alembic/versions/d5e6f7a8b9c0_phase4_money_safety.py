"""phase 4: double-entry journal, reconciliation, refund safety net, review flags

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-25 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.uuid_type import UUIDType

revision: str = 'd5e6f7a8b9c0'
down_revision: str | Sequence[str] | None = 'c4d5e6f7a8b9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        'payment_orders', 'status',
        existing_type=sa.Enum('CREATED', 'ATTEMPTED', 'PAID', 'FAILED', 'EXPIRED', name='payment_order_status'),
        type_=sa.Enum('CREATED', 'ATTEMPTED', 'PAID', 'FAILED', 'EXPIRED', 'NEEDS_REFUND', 'REFUNDED', name='payment_order_status'),
        existing_nullable=False,
    )
    op.add_column('payment_orders', sa.Column('captured_payment_id', sa.String(length=100), nullable=True))
    op.add_column('payment_orders', sa.Column('refund_id', sa.String(length=100), nullable=True))

    op.create_table(
        'ledger_accounts',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('code', sa.String(length=80), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('account_type', sa.Enum('ASSET', 'LIABILITY', 'INCOME', name='ledger_account_type'), nullable=False),
        sa.Column('user_id', UUIDType(length=16), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    op.create_index('ix_ledger_accounts_user_id', 'ledger_accounts', ['user_id'])

    op.create_table(
        'journal_entries',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.Column('reference_type', sa.String(length=30), nullable=True),
        sa.Column('reference_id', UUIDType(length=16), nullable=True),
        sa.Column('idempotency_key', sa.String(length=160), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('idempotency_key'),
    )
    op.create_index('ix_journal_entries_reference_id', 'journal_entries', ['reference_id'])
    op.create_index('ix_journal_entries_created_at', 'journal_entries', ['created_at'])

    op.create_table(
        'journal_lines',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('entry_id', UUIDType(length=16), nullable=False),
        sa.Column('account_id', UUIDType(length=16), nullable=False),
        sa.Column('debit', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('credit', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.CheckConstraint('debit >= 0 AND credit >= 0', name='ck_journal_lines_non_negative'),
        sa.CheckConstraint('(debit = 0) <> (credit = 0)', name='ck_journal_lines_one_side'),
        sa.ForeignKeyConstraint(['account_id'], ['ledger_accounts.id']),
        sa.ForeignKeyConstraint(['entry_id'], ['journal_entries.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_journal_lines_entry_id', 'journal_lines', ['entry_id'])
    op.create_index('ix_journal_lines_account_id', 'journal_lines', ['account_id'])

    op.create_table(
        'reconciliation_runs',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('business_date', sa.Date(), nullable=False),
        sa.Column('status', sa.Enum('OK', 'EXCEPTIONS', 'FAILED', name='reconciliation_status'), nullable=False),
        sa.Column('psp_items', sa.Integer(), nullable=False),
        sa.Column('matched', sa.Integer(), nullable=False),
        sa.Column('exceptions_found', sa.Integer(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('business_date'),
    )
    op.create_table(
        'reconciliation_exceptions',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('run_id', UUIDType(length=16), nullable=True),
        sa.Column('fingerprint', sa.String(length=200), nullable=False),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('provider_order_id', sa.String(length=100), nullable=True),
        sa.Column('provider_payment_id', sa.String(length=100), nullable=True),
        sa.Column('payment_order_id', UUIDType(length=16), nullable=True),
        sa.Column('expected_amount', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('actual_amount', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('detail', sa.String(length=500), nullable=False),
        sa.Column('status', sa.Enum('OPEN', 'RESOLVED', name='reconciliation_exception_status'), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('resolved_by', UUIDType(length=16), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['run_id'], ['reconciliation_runs.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('fingerprint'),
    )
    op.create_index('ix_reconciliation_exceptions_run_id', 'reconciliation_exceptions', ['run_id'])
    op.create_index('ix_reconciliation_exceptions_status', 'reconciliation_exceptions', ['status'])

    op.create_table(
        'review_flags',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('user_id', UUIDType(length=16), nullable=False),
        sa.Column('withdrawal_request_id', UUIDType(length=16), nullable=True),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('detail', sa.String(length=500), nullable=False),
        sa.Column('status', sa.Enum('OPEN', 'CLEARED', 'BLOCKED', name='review_flag_status'), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('resolved_by', UUIDType(length=16), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['withdrawal_request_id'], ['withdrawal_requests.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_review_flags_user_id', 'review_flags', ['user_id'])
    op.create_index('ix_review_flags_withdrawal_request_id', 'review_flags', ['withdrawal_request_id'])
    op.create_index('ix_review_flags_status', 'review_flags', ['status'])

    op.create_table(
        'payment_events',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('provider', sa.String(length=30), nullable=False),
        sa.Column('event_id', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'event_id', name='uq_payment_events_provider_event'),
    )


def downgrade() -> None:
    op.drop_table('payment_events')
    op.drop_table('review_flags')
    op.drop_table('reconciliation_exceptions')
    op.drop_table('reconciliation_runs')
    op.drop_table('journal_lines')
    op.drop_table('journal_entries')
    op.drop_table('ledger_accounts')
    op.drop_column('payment_orders', 'refund_id')
    op.drop_column('payment_orders', 'captured_payment_id')
    op.execute("UPDATE payment_orders SET status = 'FAILED' WHERE status IN ('NEEDS_REFUND', 'REFUNDED')")
    op.alter_column(
        'payment_orders', 'status',
        existing_type=sa.Enum('CREATED', 'ATTEMPTED', 'PAID', 'FAILED', 'EXPIRED', 'NEEDS_REFUND', 'REFUNDED', name='payment_order_status'),
        type_=sa.Enum('CREATED', 'ATTEMPTED', 'PAID', 'FAILED', 'EXPIRED', name='payment_order_status'),
        existing_nullable=False,
    )
