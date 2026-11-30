"""create business schedule tables

Revision ID: 7a8d1c4e92f0
Revises: 2726fcc43b13
Create Date: 2026-11-30 09:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7a8d1c4e92f0"
down_revision: Union[str, Sequence[str], None] = "2726fcc43b13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "business_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_business_settings_singleton"),
        sa.CheckConstraint(
            "length(trim(timezone_name)) > 0",
            name="ck_business_settings_timezone_not_blank",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "weekly_hours",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(timezone=False), nullable=False),
        sa.Column("closes_at", sa.Time(timezone=False), nullable=False),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_weekly_hours_weekday_range"),
        sa.CheckConstraint("opens_at < closes_at", name="ck_weekly_hours_positive_interval"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("weekday", "opens_at", name="uq_weekly_hours_day_open"),
    )
    op.create_table(
        "schedule_exceptions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("exception_date", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exception_date", name="uq_schedule_exceptions_date"),
    )
    op.create_table(
        "schedule_exception_intervals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("exception_id", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(timezone=False), nullable=False),
        sa.Column("closes_at", sa.Time(timezone=False), nullable=False),
        sa.CheckConstraint(
            "opens_at < closes_at",
            name="ck_schedule_exception_intervals_positive_interval",
        ),
        sa.ForeignKeyConstraint(
            ["exception_id"],
            ["schedule_exceptions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exception_id",
            "opens_at",
            name="uq_schedule_exception_intervals_open",
        ),
    )


def downgrade() -> None:
    op.drop_table("schedule_exception_intervals")
    op.drop_table("schedule_exceptions")
    op.drop_table("weekly_hours")
    op.drop_table("business_settings")
