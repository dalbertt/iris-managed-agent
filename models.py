from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date as SQLDate,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time as SQLTime,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_services_name_not_blank"),
        CheckConstraint("price >= 0 AND price <> 'NaN'::numeric", name="ck_services_price_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_services_currency_format"),
        CheckConstraint("duration_minutes > 0", name="ck_services_duration_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class BusinessSettings(Base):
    __tablename__ = "business_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_business_settings_singleton"),
        CheckConstraint(
            "length(trim(timezone_name)) > 0",
            name="ck_business_settings_timezone_not_blank",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False)


class WeeklyHours(Base):
    __tablename__ = "weekly_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_weekly_hours_weekday_range"),
        CheckConstraint("opens_at < closes_at", name="ck_weekly_hours_positive_interval"),
        UniqueConstraint("weekday", "opens_at", name="uq_weekly_hours_day_open"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    opens_at: Mapped[time] = mapped_column(SQLTime(timezone=False), nullable=False)
    closes_at: Mapped[time] = mapped_column(SQLTime(timezone=False), nullable=False)


class ScheduleException(Base):
    __tablename__ = "schedule_exceptions"
    __table_args__ = (
        UniqueConstraint("exception_date", name="uq_schedule_exceptions_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exception_date: Mapped[date] = mapped_column(SQLDate, nullable=False)


class ScheduleExceptionInterval(Base):
    __tablename__ = "schedule_exception_intervals"
    __table_args__ = (
        CheckConstraint(
            "opens_at < closes_at",
            name="ck_schedule_exception_intervals_positive_interval",
        ),
        UniqueConstraint(
            "exception_id",
            "opens_at",
            name="uq_schedule_exception_intervals_open",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exception_id: Mapped[int] = mapped_column(
        ForeignKey("schedule_exceptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    opens_at: Mapped[time] = mapped_column(SQLTime(timezone=False), nullable=False)
    closes_at: Mapped[time] = mapped_column(SQLTime(timezone=False), nullable=False)


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "isfinite(starts_at) AND isfinite(ends_at) AND starts_at < ends_at",
            name="ck_appointments_valid_interval",
        ),
        CheckConstraint(
            "status IN ('confirmed', 'cancelled')",
            name="ck_appointments_status",
        ),
        ExcludeConstraint(
            (text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            where=text("status = 'confirmed'"),
            using="gist",
            name="ex_appointments_confirmed_no_overlap",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BookingProposal(Base):
    __tablename__ = "booking_proposals"
    __table_args__ = (
        CheckConstraint(
            "isfinite(starts_at) AND isfinite(ends_at) AND starts_at < ends_at",
            name="ck_booking_proposals_valid_interval",
        ),
        CheckConstraint("duration_minutes > 0", name="ck_booking_proposals_duration_positive"),
        UniqueConstraint("appointment_id", name="uq_booking_proposals_appointment"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    appointment_id: Mapped[int | None] = mapped_column(ForeignKey("appointments.id"))


class NotificationEvent(Base):
    __tablename__ = "notification_events"
    __table_args__ = (
        UniqueConstraint("appointment_id", name="uq_notification_events_appointment"),
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'unknown')",
            name="ck_notification_events_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    error_code: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
