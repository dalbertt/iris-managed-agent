"""create notification events

Revision ID: 2f38d61a0c9b
Revises: 19d7f0ab2c41
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2f38d61a0c9b"
down_revision: Union[str, Sequence[str], None] = "19d7f0ab2c41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notification_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("appointment_id", sa.Integer(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'unknown')",
            name="ck_notification_events_status",
        ),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("appointment_id", name="uq_notification_events_appointment"),
    )


def downgrade() -> None:
    op.drop_table("notification_events")
