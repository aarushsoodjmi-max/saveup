"""phase 3: auto-save, milestones, settings, devices, jobs, release, deletion

Revision ID: c4d5e6f7a8b9
Revises: 9f3c1a7e5b20
Create Date: 2026-12-23 10:00:00.000000

"""
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa

from alembic import op
from app.core.uuid_type import UUIDType

revision: str = 'c4d5e6f7a8b9'
down_revision: str | Sequence[str] | None = '9f3c1a7e5b20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (code, title, description, metric, required_value)
ACHIEVEMENTS = [
    ("FIRST_DEPOSIT", "First step", "Make your first deposit.", "DEPOSIT_COUNT", 1),
    ("SAVED_1K", "₹1,000 saved", "Save a total of ₹1,000.", "TOTAL_SAVED", 1000),
    ("SAVED_10K", "₹10,000 saved", "Save a total of ₹10,000.", "TOTAL_SAVED", 10000),
    ("SAVED_1L", "₹1 lakh saved", "Save a total of ₹1,00,000.", "TOTAL_SAVED", 100000),
    ("STREAK_7", "One-week streak", "Save 7 days in a row.", "STREAK_DAYS", 7),
    ("STREAK_30", "One-month streak", "Save 30 days in a row.", "STREAK_DAYS", 30),
    ("FIRST_GOAL_DONE", "Goal achieved", "Complete your first goal.", "GOALS_COMPLETED", 1),
    ("ONE_YEAR", "One year of SaveUp", "Be a SaveUp member for a year.", "ACCOUNT_AGE_DAYS", 365),
]


def upgrade() -> None:
    # --- enums that grew ---
    op.alter_column(
        'goals', 'status',
        existing_type=sa.Enum('ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED', name='goal_status'),
        type_=sa.Enum('ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED', 'RELEASED', name='goal_status'),
        existing_nullable=False,
    )
    op.alter_column(
        'achievements', 'metric',
        existing_type=sa.Enum('TOTAL_SAVED', 'STREAK_DAYS', 'GOALS_COMPLETED', name='achievement_metric'),
        type_=sa.Enum(
            'TOTAL_SAVED', 'STREAK_DAYS', 'GOALS_COMPLETED', 'DEPOSIT_COUNT', 'ACCOUNT_AGE_DAYS',
            name='achievement_metric',
        ),
        existing_nullable=False,
    )

    # --- columns on existing tables ---
    op.add_column('goals', sa.Column('released_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('deletion_requested_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('deletion_scheduled_for', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('notifications', sa.Column('deep_link', sa.String(length=200), nullable=True))
    op.add_column('refresh_tokens', sa.Column('device_id', sa.String(length=64), nullable=True))
    op.add_column('refresh_tokens', sa.Column('device_name', sa.String(length=100), nullable=True))
    op.add_column('refresh_tokens', sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('refresh_tokens', sa.Column('ip_address', sa.String(length=45), nullable=True))

    # --- new tables ---
    op.create_table(
        'auto_save_plans',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('user_id', UUIDType(length=16), nullable=False),
        sa.Column('goal_id', UUIDType(length=16), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('frequency', sa.Enum('WEEKLY', 'MONTHLY', name='auto_save_frequency'), nullable=False),
        sa.Column('day_of_week', sa.SmallInteger(), nullable=True),
        sa.Column('day_of_month', sa.SmallInteger(), nullable=True),
        sa.Column('status', sa.Enum('ACTIVE', 'PAUSED', 'CANCELLED', name='auto_save_status'), nullable=False),
        sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('retry_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failure_count', sa.Integer(), nullable=False),
        sa.Column('pause_reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_auto_save_plans_amount_positive'),
        sa.ForeignKeyConstraint(['goal_id'], ['goals.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_auto_save_plans_goal_id', 'auto_save_plans', ['goal_id'])
    op.create_index('ix_auto_save_plans_user_id', 'auto_save_plans', ['user_id'])
    op.create_index('ix_auto_save_plans_status', 'auto_save_plans', ['status'])
    op.create_index('ix_auto_save_plans_next_run_at', 'auto_save_plans', ['next_run_at'])

    op.create_table(
        'auto_save_runs',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('plan_id', UUIDType(length=16), nullable=False),
        sa.Column('scheduled_for', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.Enum('SUCCESS', 'FAILED', 'SKIPPED', 'MISSED', name='auto_save_run_status'), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('transaction_id', UUIDType(length=16), nullable=True),
        sa.Column('failure_reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['auto_save_plans.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['transaction_id'], ['transactions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'scheduled_for', name='uq_auto_save_runs_plan_scheduled'),
    )
    op.create_index('ix_auto_save_runs_plan_id', 'auto_save_runs', ['plan_id'])

    op.create_table(
        'goal_milestones',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('goal_id', UUIDType(length=16), nullable=False),
        sa.Column('threshold', sa.SmallInteger(), nullable=False),
        sa.Column('reached_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['goal_id'], ['goals.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('goal_id', 'threshold', name='uq_goal_milestones_goal_threshold'),
    )
    op.create_index('ix_goal_milestones_goal_id', 'goal_milestones', ['goal_id'])

    op.create_table(
        'user_settings',
        sa.Column('user_id', UUIDType(length=16), nullable=False),
        sa.Column('timezone', sa.String(length=64), nullable=False),
        sa.Column('language', sa.String(length=8), nullable=False),
        sa.Column('theme', sa.String(length=10), nullable=False),
        sa.Column('notify_reminders', sa.Boolean(), nullable=False),
        sa.Column('notify_goals', sa.Boolean(), nullable=False),
        sa.Column('notify_payments', sa.Boolean(), nullable=False),
        sa.Column('notify_achievements', sa.Boolean(), nullable=False),
        sa.Column('quiet_hours_start', sa.SmallInteger(), nullable=True),
        sa.Column('quiet_hours_end', sa.SmallInteger(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )

    op.create_table(
        'devices',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('user_id', UUIDType(length=16), nullable=False),
        sa.Column('device_id', sa.String(length=64), nullable=False),
        sa.Column('device_name', sa.String(length=100), nullable=True),
        sa.Column('platform', sa.Enum('ANDROID', 'IOS', 'WEB', name='device_platform'), nullable=False),
        sa.Column('push_token', sa.String(length=512), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'device_id', name='uq_devices_user_device'),
    )
    op.create_index('ix_devices_user_id', 'devices', ['user_id'])

    op.create_table(
        'job_runs',
        sa.Column('id', UUIDType(length=16), nullable=False),
        sa.Column('job_name', sa.String(length=64), nullable=False),
        sa.Column('status', sa.Enum('RUNNING', 'OK', 'FAILED', name='job_run_status'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('items_processed', sa.Integer(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_job_runs_job_name', 'job_runs', ['job_name'])
    op.create_index('ix_job_runs_started_at', 'job_runs', ['started_at'])

    # --- seed the achievement catalogue (idempotent on `code`) ---
    achievements = sa.table(
        'achievements',
        sa.column('id', UUIDType(length=16)),
        sa.column('code', sa.String),
        sa.column('title', sa.String),
        sa.column('description', sa.Text),
        sa.column('metric', sa.String),
        sa.column('required_value', sa.Numeric),
        sa.column('created_at', sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    existing = {row[0] for row in bind.execute(sa.text("SELECT code FROM achievements"))}
    now = datetime.now(UTC)
    rows = [
        {"id": uuid4(), "code": c, "title": t, "description": d, "metric": m, "required_value": v, "created_at": now}
        for (c, t, d, m, v) in ACHIEVEMENTS
        if c not in existing
    ]
    if rows:
        op.bulk_insert(achievements, rows)


def downgrade() -> None:
    op.execute("DELETE FROM user_achievements WHERE achievement_id IN (SELECT id FROM achievements WHERE metric IN ('DEPOSIT_COUNT','ACCOUNT_AGE_DAYS'))")
    op.execute("DELETE FROM achievements WHERE metric IN ('DEPOSIT_COUNT','ACCOUNT_AGE_DAYS')")
    codes = ",".join(f"'{c}'" for c, *_ in ACHIEVEMENTS)
    op.execute(f"DELETE FROM user_achievements WHERE achievement_id IN (SELECT id FROM achievements WHERE code IN ({codes}))")
    op.execute(f"DELETE FROM achievements WHERE code IN ({codes})")

    op.drop_table('job_runs')
    op.drop_table('devices')
    op.drop_table('user_settings')
    op.drop_table('goal_milestones')
    op.drop_table('auto_save_runs')
    op.drop_table('auto_save_plans')

    op.drop_column('refresh_tokens', 'ip_address')
    op.drop_column('refresh_tokens', 'last_used_at')
    op.drop_column('refresh_tokens', 'device_name')
    op.drop_column('refresh_tokens', 'device_id')
    op.drop_column('notifications', 'deep_link')
    op.drop_column('users', 'deleted_at')
    op.drop_column('users', 'deletion_scheduled_for')
    op.drop_column('users', 'deletion_requested_at')
    op.drop_column('goals', 'released_at')

    op.execute("UPDATE goals SET status = 'COMPLETED' WHERE status = 'RELEASED'")
    op.alter_column(
        'achievements', 'metric',
        existing_type=sa.Enum('TOTAL_SAVED', 'STREAK_DAYS', 'GOALS_COMPLETED', 'DEPOSIT_COUNT', 'ACCOUNT_AGE_DAYS', name='achievement_metric'),
        type_=sa.Enum('TOTAL_SAVED', 'STREAK_DAYS', 'GOALS_COMPLETED', name='achievement_metric'),
        existing_nullable=False,
    )
    op.alter_column(
        'goals', 'status',
        existing_type=sa.Enum('ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED', 'RELEASED', name='goal_status'),
        type_=sa.Enum('ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED', name='goal_status'),
        existing_nullable=False,
    )
