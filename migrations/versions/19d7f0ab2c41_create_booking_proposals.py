"""create booking proposals

Revision ID: 19d7f0ab2c41
Revises: 5b91e2d4a7c3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "19d7f0ab2c41"
down_revision: Union[str, Sequence[str], None] = "5b91e2d4a7c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "booking_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("appointment_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "isfinite(starts_at) AND isfinite(ends_at) AND starts_at < ends_at",
            name="ck_booking_proposals_valid_interval",
        ),
        sa.CheckConstraint("duration_minutes > 0", name="ck_booking_proposals_duration_positive"),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"]),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("appointment_id", name="uq_booking_proposals_appointment"),
    )


def downgrade() -> None:
    op.drop_table("booking_proposals")
