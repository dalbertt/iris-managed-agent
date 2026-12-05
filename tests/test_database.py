import os
import json
import importlib
import threading
import time as time_module
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from deep_agent import get_agent
from database import create_database_engine, database_url
from middleware.business_time import business_time_context
from models import (
    Appointment,
    BusinessSettings,
    ScheduleException,
    ScheduleExceptionInterval,
    Service,
    WeeklyHours,
)
from seed_business_schedule import (
    BUSINESS_TIMEZONE,
    DEMO_WEEKLY_HOURS,
    seed_business_schedule,
)
from seed_services import seed_services
from tools.availability import _local_to_utc, consultar_disponibilidad
from tools.booking import agendar_cita, preparar_reserva
from tools.schedule import consultar_horarios
from tools.services import listar_servicios


appointment_migration = importlib.import_module(
    "migrations.versions.5b91e2d4a7c3_create_appointments_table"
)


class DatabaseConfigurationTests(unittest.TestCase):
    def test_password_with_url_special_characters_is_preserved(self) -> None:
        with patch.dict(os.environ, {"IRIS_POSTGRES_PASSWORD": "a@b:c/%"}, clear=True):
            url = database_url()
        self.assertEqual(url.password, "a@b:c/%")
        self.assertNotIn("a@b:c/%", str(url))

    def test_missing_password_is_explicit(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "IRIS_POSTGRES_PASSWORD"):
                database_url()


class AgentToolRegistrationTests(unittest.TestCase):
    def test_schedule_tool_is_registered_on_the_agent(self) -> None:
        get_agent.cache_clear()
        try:
            with patch("deep_agent.create_deep_agent") as create_agent:
                get_agent()
        finally:
            get_agent.cache_clear()

        self.assertIn(consultar_horarios, create_agent.call_args.kwargs["tools"])
        self.assertIn(consultar_disponibilidad, create_agent.call_args.kwargs["tools"])

    def test_booking_is_enabled_only_for_studio(self) -> None:
        get_agent.cache_clear()
        try:
            with patch("deep_agent.create_deep_agent") as create_agent:
                get_agent()
                get_agent(studio_booking=True)
        finally:
            get_agent.cache_clear()

        api_config, studio_config = [call.kwargs for call in create_agent.call_args_list]
        self.assertNotIn(agendar_cita, api_config["tools"])
        self.assertIn(preparar_reserva, studio_config["tools"])
        self.assertIn(agendar_cita, studio_config["tools"])
        self.assertEqual(
            studio_config["interrupt_on"]["agendar_cita"]["allowed_decisions"],
            ["approve", "reject"],
        )


@unittest.skipUnless(
    os.environ.get("IRIS_TEST_DATABASE") == "1",
    "Set IRIS_TEST_DATABASE=1 to run PostgreSQL integration tests.",
)
class DatabaseIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine()
        self.addCleanup(self.engine.dispose)
        self.connection = self.engine.connect()
        self.addCleanup(self.connection.close)
        self.transaction = self.connection.begin()
        self.addCleanup(self.transaction.rollback)
        self.session = Session(bind=self.connection)
        self.addCleanup(self.session.close)

    def test_business_time_context_reads_postgresql_timezone(self) -> None:
        settings = self.session.get(BusinessSettings, 1)
        self.assertIsNotNone(settings, "La configuración horaria debe estar cargada.")
        instant = datetime(2030, 1, 2, 2, 30, tzinfo=timezone.utc)
        with patch("middleware.business_time.utc_now", return_value=instant):
            context = business_time_context()
        self.assertIn(settings.timezone_name, context)
        self.assertIn(instant.astimezone(ZoneInfo(settings.timezone_name)).isoformat(), context)

    def test_service_defaults_and_database_constraints(self) -> None:
        service = Service(
            id=-int(uuid4().int % 2_000_000_000 + 1),
            name="Servicio de prueba",
            price=Decimal("300.00"),
            currency="UYU",
            duration_minutes=45,
        )
        self.session.add(service)
        self.session.flush()
        self.session.refresh(service)
        self.assertEqual(service.price, Decimal("300.00"))
        self.assertTrue(service.active)

        invalid_values = (
            {"name": "  "},
            {"price": Decimal("-1")},
            {"price": Decimal("NaN")},
            {"currency": "uyu"},
            {"duration_minutes": 0},
        )
        for overrides in invalid_values:
            values = {
                "id": -int(uuid4().int % 2_000_000_000 + 1),
                "name": "Servicio inválido",
                "price": Decimal("100.00"),
                "currency": "UYU",
                "duration_minutes": 30,
            }
            values.update(overrides)
            with self.subTest(overrides=overrides):
                with self.assertRaises(IntegrityError):
                    with self.session.begin_nested():
                        self.session.add(Service(**values))
                        self.session.flush()

    def create_isolated_service_table(self) -> None:
        schema = "seed_test_" + uuid4().hex
        self.connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        Service.__table__.create(self.connection)

    def create_isolated_schedule_tables(self) -> None:
        schema = "schedule_test_" + uuid4().hex
        self.connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        for table in (
            BusinessSettings.__table__,
            WeeklyHours.__table__,
            ScheduleException.__table__,
            ScheduleExceptionInterval.__table__,
        ):
            table.create(self.connection)

    def create_isolated_appointment_tables(self) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        schema = "appointment_test_" + uuid4().hex
        self.connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        Service.__table__.create(self.connection)
        with Operations.context(MigrationContext.configure(self.connection)):
            appointment_migration.upgrade()

    def test_seed_loads_empty_catalog_and_preserves_existing_changes(self) -> None:
        self.create_isolated_service_table()
        self.assertEqual(seed_services(self.session), 3)
        services = list(self.session.scalars(select(Service).order_by(Service.name)))
        self.assertEqual(len(services), 3)
        self.assertTrue(all(service.active and service.currency == "UYU" for service in services))
        services[0].price = Decimal("999.00")
        self.session.flush()

        with self.assertRaisesRegex(RuntimeError, "no está vacía"):
            seed_services(self.session)
        self.session.refresh(services[0])
        self.assertEqual(services[0].price, Decimal("999.00"))
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Service)), 3)

    def test_seed_failure_does_not_leave_partial_catalog(self) -> None:
        self.create_isolated_service_table()
        invalid_services = (
            {"name": "Válido", "price": Decimal("100.00"), "currency": "UYU", "duration_minutes": 30},
            {"name": "Inválido", "price": Decimal("-1"), "currency": "UYU", "duration_minutes": 30},
        )
        with patch("seed_services.DEMO_SERVICES", invalid_services):
            with self.assertRaises(IntegrityError):
                with self.session.begin_nested():
                    seed_services(self.session)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Service)), 0)

    def test_schedule_seed_loads_timezone_and_weekly_hours_without_overwriting(self) -> None:
        self.create_isolated_schedule_tables()
        self.assertEqual(seed_business_schedule(self.session), 6)

        settings = self.session.get(BusinessSettings, 1)
        hours = list(
            self.session.scalars(select(WeeklyHours).order_by(WeeklyHours.weekday))
        )
        self.assertIsNotNone(settings)
        self.assertEqual(settings.timezone_name, BUSINESS_TIMEZONE)
        self.assertEqual(
            [(hour.weekday, hour.opens_at, hour.closes_at) for hour in hours],
            [
                (values["weekday"], values["opens_at"], values["closes_at"])
                for values in DEMO_WEEKLY_HOURS
            ],
        )

        hours[0].closes_at = time(18, 30)
        self.session.flush()
        with self.assertRaisesRegex(RuntimeError, "no está vacía"):
            seed_business_schedule(self.session)
        self.session.refresh(hours[0])
        self.assertEqual(hours[0].closes_at, time(18, 30))

    def test_schedule_constraints_and_date_exceptions(self) -> None:
        self.create_isolated_schedule_tables()
        self.session.add(BusinessSettings(id=1, timezone_name=BUSINESS_TIMEZONE))
        self.session.add_all(
            [
                ScheduleException(exception_date=date(2026, 12, 25)),
                ScheduleException(exception_date=date(2026, 12, 26)),
            ]
        )
        self.session.flush()
        closed_date = self.session.scalar(
            select(ScheduleException).where(
                ScheduleException.exception_date == date(2026, 12, 25)
            )
        )
        special_date = self.session.scalar(
            select(ScheduleException).where(
                ScheduleException.exception_date == date(2026, 12, 26)
            )
        )
        interval = ScheduleExceptionInterval(
            exception_id=special_date.id,
            opens_at=time(10),
            closes_at=time(13),
        )
        self.session.add(interval)
        self.session.flush()
        self.assertEqual(
            self.session.scalar(
                select(func.count())
                .select_from(ScheduleExceptionInterval)
                .where(ScheduleExceptionInterval.exception_id == closed_date.id)
            ),
            0,
        )
        self.assertEqual(interval.closes_at, time(13))

        invalid_values = (
            BusinessSettings(id=2, timezone_name=BUSINESS_TIMEZONE),
            BusinessSettings(id=1, timezone_name=""),
            WeeklyHours(weekday=0, opens_at=time(10), closes_at=time(19)),
            WeeklyHours(weekday=1, opens_at=time(10), closes_at=time(10)),
            ScheduleException(exception_date=date(2026, 12, 25)),
            ScheduleExceptionInterval(
                exception_id=special_date.id,
                opens_at=time(13),
                closes_at=time(10),
            ),
        )
        for invalid_value in invalid_values:
            with self.subTest(value=invalid_value):
                with self.assertRaises(IntegrityError):
                    with self.session.begin_nested():
                        self.session.add(invalid_value)
                        self.session.flush()

    def test_schedule_seed_failure_does_not_leave_partial_data(self) -> None:
        self.create_isolated_schedule_tables()
        invalid_hours = (
            {"weekday": 8, "opens_at": time(10), "closes_at": time(19)},
        )
        with patch("seed_business_schedule.DEMO_WEEKLY_HOURS", invalid_hours):
            with self.assertRaises(IntegrityError):
                with self.session.begin_nested():
                    seed_business_schedule(self.session)
        self.assertIsNone(self.session.get(BusinessSettings, 1))
        self.assertEqual(self.session.scalar(select(func.count()).select_from(WeeklyHours)), 0)

    def test_schedule_tool_returns_weekly_and_effective_date_hours(self) -> None:
        self.create_isolated_schedule_tables()
        seed_business_schedule(self.session)

        closed_exception = ScheduleException(exception_date=date(2026, 12, 25))
        special_exception = ScheduleException(exception_date=date(2026, 12, 26))
        self.session.add_all([closed_exception, special_exception])
        self.session.flush()
        self.session.add_all(
            [
                ScheduleExceptionInterval(
                    exception_id=special_exception.id,
                    opens_at=time(11),
                    closes_at=time(13),
                ),
                ScheduleExceptionInterval(
                    exception_id=special_exception.id,
                    opens_at=time(14),
                    closes_at=time(16),
                ),
            ]
        )
        self.session.flush()

        with patch("tools.schedule.create_database_engine") as create_engine:
            with patch(
                "tools.schedule.Session",
                return_value=nullcontext(self.session),
            ):
                weekly = json.loads(consultar_horarios.invoke({}))
                closed = json.loads(
                    consultar_horarios.invoke({"fecha": "2026-12-25"})
                )
                special = json.loads(
                    consultar_horarios.invoke({"fecha": "2026-12-26"})
                )
                regular = json.loads(
                    consultar_horarios.invoke({"fecha": "2026-12-28"})
                )

        self.assertEqual(weekly["zona_horaria"], BUSINESS_TIMEZONE)
        self.assertEqual(len(weekly["horario_semanal"]), 7)
        self.assertEqual(weekly["horario_semanal"][6]["estado"], "cerrado")
        self.assertEqual(len(weekly["excepciones"]), 2)
        self.assertEqual(closed["estado"], "cerrado")
        self.assertEqual(closed["origen"], "excepcion")
        self.assertEqual(special["estado"], "abierto")
        self.assertEqual(special["origen"], "excepcion")
        self.assertEqual(
            special["intervalos"],
            [
                {"abre": time(11).isoformat(), "cierra": time(13).isoformat()},
                {"abre": time(14).isoformat(), "cierra": time(16).isoformat()},
            ],
        )
        self.assertEqual(regular["origen"], "horario_semanal")
        self.assertEqual(regular["intervalos"][0]["abre"], time(10).isoformat())
        self.assertEqual(create_engine.return_value.dispose.call_count, 4)

    def test_availability_uses_hours_exceptions_appointments_and_local_clock(self) -> None:
        self.create_isolated_appointment_tables()
        for table in (
            BusinessSettings.__table__,
            WeeklyHours.__table__,
            ScheduleException.__table__,
            ScheduleExceptionInterval.__table__,
        ):
            table.create(self.connection)
        self.session.add(BusinessSettings(id=1, timezone_name=BUSINESS_TIMEZONE))
        self.session.add_all(
            WeeklyHours(weekday=day, opens_at=time(10), closes_at=time(19))
            for day in range(1, 8)
        )
        self.session.add_all([
            Service(id=1, name="Una hora", price=100, currency="UYU", duration_minutes=60),
            Service(id=2, name="Corto", price=100, currency="UYU", duration_minutes=20),
            Service(id=3, name="Inactivo", price=100, currency="UYU",
                    duration_minutes=45, active=False),
            Service(id=4, name="Intermedio", price=100, currency="UYU", duration_minutes=45),
        ])
        self.session.add_all([
            ScheduleException(id=1, exception_date=date(2030, 1, 4)),
            ScheduleException(id=2, exception_date=date(2030, 1, 5)),
        ])
        self.session.flush()
        self.session.add(ScheduleExceptionInterval(
            exception_id=2, opens_at=time(12), closes_at=time(13),
        ))
        self.session.add_all([
            Appointment(
                service_id=1,
                starts_at=datetime(2030, 1, 3, 13, 30, tzinfo=timezone.utc),
                ends_at=datetime(2030, 1, 3, 14, 30, tzinfo=timezone.utc),
                status="confirmed",
            ),
            Appointment(
                service_id=1,
                starts_at=datetime(2030, 1, 3, 15, 0, tzinfo=timezone.utc),
                ends_at=datetime(2030, 1, 3, 16, 0, tzinfo=timezone.utc),
                status="cancelled",
            ),
        ])
        self.session.flush()

        with patch("tools.availability.create_database_engine") as create_engine, \
             patch("tools.availability.Session", return_value=nullcontext(self.session)), \
             patch("tools.availability._utc_now",
                   return_value=datetime(2030, 1, 2, 2, 30, tzinfo=timezone.utc)):
            cases = (
                (1, "2030-01-02", "10:10", "disponible"),
                (1, "2030-01-03", "10:10", "ocupado"),
                (1, "2030-01-03", "11:00", "ocupado"),
                (2, "2030-01-03", "10:10", "disponible"),
                (1, "2030-01-03", "11:30", "disponible"),
                (1, "2030-01-03", "12:10", "disponible"),
                (1, "2030-01-03", "18:00", "disponible"),
                (1, "2030-01-03", "18:01", "fuera_del_horario"),
                (2, "2030-01-03", "18:40", "disponible"),
                (4, "2030-01-03", "18:15", "disponible"),
                (1, "2030-01-04", "10:00", "fuera_del_horario"),
                (1, "2030-01-05", "12:00", "disponible"),
                (1, "2030-01-05", "11:30", "fuera_del_horario"),
                (1, "2030-01-01", "23:30", "inicio_no_futuro"),
                (1, "2030-01-31", "10:00", "disponible"),
                (1, "2030-02-01", "10:00", "fuera_del_horizonte"),
            )
            for service_id, day, hour, reason in cases:
                with self.subTest(day=day, hour=hour, service_id=service_id):
                    result = json.loads(consultar_disponibilidad.invoke(
                        {"servicio_id": service_id, "fecha": day, "hora": hour}
                    ))
                    self.assertEqual(result["motivo"], reason)
                    self.assertEqual(result["disponible"], reason == "disponible")
                    self.assertTrue(result["no_reserva"])
                    self.assertEqual(result["zona_horaria"], BUSINESS_TIMEZONE)
            for service_id in (3, 999):
                with self.assertRaisesRegex(ValueError, "no existe o no está activo"):
                    consultar_disponibilidad.invoke(
                        {"servicio_id": service_id, "fecha": "2030-01-03", "hora": "10:00"}
                    )

            self.session.add(WeeklyHours(weekday=1, opens_at=time(11), closes_at=time(12)))
            self.session.flush()
            with self.assertRaisesRegex(RuntimeError, "solapadas"):
                consultar_disponibilidad.invoke(
                    {"servicio_id": 1, "fecha": "2030-01-03", "hora": "12:00"}
                )
            settings = self.session.get(BusinessSettings, 1)
            settings.timezone_name = "Zona/Inexistente"
            self.session.flush()
            with self.assertRaisesRegex(RuntimeError, "zona horaria configurada"):
                consultar_disponibilidad.invoke(
                    {"servicio_id": 1, "fecha": "2030-01-03", "hora": "12:00"}
                )
        self.assertEqual(
            create_engine.return_value.execution_options.call_args.kwargs["isolation_level"],
            "REPEATABLE READ",
        )

    def test_appointment_integrity_and_cancelled_intervals(self) -> None:
        self.create_isolated_appointment_tables()
        service = Service(
            name="Prueba", price=Decimal("100.00"), currency="UYU", duration_minutes=60
        )
        self.session.add(service)
        self.session.flush()
        start = datetime(2030, 1, 5, 13, tzinfo=timezone.utc)

        def appointment(start_offset: int, end_offset: int, status: str) -> Appointment:
            return Appointment(
                service_id=service.id,
                starts_at=start + timedelta(minutes=start_offset),
                ends_at=start + timedelta(minutes=end_offset),
                status=status,
            )

        first = appointment(0, 60, "confirmed")
        first.starts_at = first.starts_at.astimezone(timezone(timedelta(hours=-3)))
        first.ends_at = first.ends_at.astimezone(timezone(timedelta(hours=-3)))
        adjacent = appointment(60, 120, "confirmed")
        cancelled = appointment(30, 90, "cancelled")
        self.session.add_all([first, adjacent, cancelled])
        self.session.flush()
        self.session.refresh(first)
        self.assertIsNotNone(first.created_at.tzinfo)
        self.assertEqual(first.starts_at, start)

        service.duration_minutes = 20
        self.session.flush()
        self.assertEqual(first.ends_at - first.starts_at, timedelta(minutes=60))

        invalid_appointments = (
            appointment(15, 30, "confirmed"),
            appointment(0, 60, "confirmed"),
            appointment(120, 120, "confirmed"),
            appointment(180, 120, "confirmed"),
            appointment(120, 180, "pending"),
            Appointment(
                service_id=-1,
                starts_at=start + timedelta(hours=3),
                ends_at=start + timedelta(hours=4),
                status="confirmed",
            ),
        )
        for invalid in invalid_appointments:
            with self.subTest(start=invalid.starts_at, end=invalid.ends_at, status=invalid.status):
                with self.assertRaises(IntegrityError):
                    with self.session.begin_nested():
                        self.session.add(invalid)
                        self.session.flush()

        with self.assertRaises(IntegrityError):
            with self.session.begin_nested():
                cancelled.status = "confirmed"
                self.session.flush()

        with self.assertRaises(IntegrityError):
            with self.session.begin_nested():
                self.session.execute(
                    text(
                        "INSERT INTO appointments (service_id, starts_at, ends_at, status) "
                        "VALUES (:service_id, :starts_at, 'infinity', 'confirmed')"
                    ),
                    {"service_id": service.id, "starts_at": start},
                )

        first.status = "cancelled"
        self.session.flush()
        self.session.add(appointment(0, 60, "confirmed"))
        self.session.flush()

    def test_appointment_model_builds_same_overlap_constraint(self) -> None:
        schema = "appointment_model_test_" + uuid4().hex
        self.connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        Service.__table__.create(self.connection)
        Appointment.__table__.create(self.connection)
        self.session.add(
            Service(id=1, name="Prueba", price=100, currency="UYU", duration_minutes=60)
        )
        self.session.flush()
        start = datetime(2030, 1, 5, 13, tzinfo=timezone.utc)
        values = {
            "service_id": 1,
            "starts_at": start,
            "ends_at": start + timedelta(hours=1),
            "status": "confirmed",
        }
        self.session.add(Appointment(**values))
        self.session.flush()
        with self.assertRaises(IntegrityError):
            with self.session.begin_nested():
                self.session.add(Appointment(**values))
                self.session.flush()

    def test_appointment_migration_can_be_reversed_in_isolated_schema(self) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        self.create_isolated_appointment_tables()
        with Operations.context(MigrationContext.configure(self.connection)):
            appointment_migration.downgrade()
            self.assertFalse(inspect(self.connection).has_table("appointments"))
            self.assertTrue(inspect(self.connection).has_table("services"))
            appointment_migration.upgrade()
        self.assertTrue(inspect(self.connection).has_table("appointments"))

    def test_tool_returns_only_active_services_with_current_values(self) -> None:
        self.create_isolated_service_table()
        self.session.add_all(
            [
                Service(name="Activa", description="Detalle", price=Decimal("125.50"),
                        currency="UYU", duration_minutes=45, active=True),
                Service(name="Inactiva", price=Decimal("200.00"),
                        currency="UYU", duration_minutes=30, active=False),
            ]
        )
        self.session.flush()
        with patch("tools.services.create_database_engine") as create_engine:
            with patch("tools.services.Session", return_value=nullcontext(self.session)):
                result = json.loads(listar_servicios.invoke({}))
        self.assertEqual(result, [{
            "id": self.session.scalar(select(Service.id).where(Service.name == "Activa")),
            "nombre": "Activa", "descripcion": "Detalle", "precio": "125.50",
            "moneda": "UYU", "duracion_minutos": 45,
        }])
        create_engine.return_value.dispose.assert_called_once()

    def test_tool_returns_empty_list_when_no_services_are_active(self) -> None:
        self.create_isolated_service_table()
        self.session.add(Service(name="Inactiva", price=Decimal("200.00"),
                                 currency="UYU", duration_minutes=30, active=False))
        self.session.flush()
        with patch("tools.services.create_database_engine"):
            with patch("tools.services.Session", return_value=nullcontext(self.session)):
                self.assertEqual(json.loads(listar_servicios.invoke({})), [])


class ServiceToolTests(unittest.TestCase):
    def test_database_failure_is_not_reported_as_empty_catalog(self) -> None:
        with patch("tools.services.create_database_engine") as create_engine:
            with patch("tools.services.Session", side_effect=RuntimeError("fallo de conexión")):
                with self.assertRaisesRegex(RuntimeError, "fallo de conexión"):
                    listar_servicios.invoke({})
        create_engine.return_value.dispose.assert_called_once()


class ScheduleToolTests(unittest.TestCase):
    def test_invalid_date_is_rejected_before_opening_database(self) -> None:
        with patch("tools.schedule.create_database_engine") as create_engine:
            with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                consultar_horarios.invoke({"fecha": "2026-02-30"})
        create_engine.assert_not_called()

    def test_database_failure_is_not_reported_as_missing_hours(self) -> None:
        with patch("tools.schedule.create_database_engine") as create_engine:
            with patch(
                "tools.schedule.Session",
                side_effect=RuntimeError("fallo de conexión"),
            ):
                with self.assertRaisesRegex(RuntimeError, "fallo de conexión"):
                    consultar_horarios.invoke({})
        create_engine.return_value.dispose.assert_called_once()


class AvailabilityToolTests(unittest.TestCase):
    def test_invalid_inputs_are_explicit_before_connecting(self) -> None:
        with patch("tools.availability.create_database_engine") as create_engine:
            for values in (
                {"servicio_id": 1, "fecha": "2030-02-30", "hora": "10:00"},
                {"servicio_id": 1, "fecha": "2030-01-03", "hora": "10:7"},
                {"servicio_id": 1, "fecha": "2030-01-03", "hora": "25:00"},
                {"servicio_id": 0, "fecha": "2030-01-03", "hora": "10:00"},
            ):
                with self.subTest(values=values), self.assertRaises(ValueError):
                    consultar_disponibilidad.invoke(values)
        create_engine.assert_not_called()

    def test_ambiguous_and_nonexistent_local_times_are_rejected(self) -> None:
        zone = ZoneInfo("America/New_York")
        for local in (datetime(2026, 3, 8, 2, 30), datetime(2026, 11, 1, 1, 30)):
            with self.subTest(local=local), self.assertRaisesRegex(ValueError, "ambigua o inexistente"):
                _local_to_utc(local, zone)

    def test_database_failure_is_not_reported_as_unavailable(self) -> None:
        with patch("tools.availability.create_database_engine") as create_engine:
            with patch("tools.availability.Session", side_effect=RuntimeError("fallo de conexión")):
                with self.assertRaisesRegex(RuntimeError, "fallo de conexión"):
                    consultar_disponibilidad.invoke(
                        {"servicio_id": 1, "fecha": "2030-01-03", "hora": "10:00"}
                    )
        create_engine.return_value.dispose.assert_called_once()


@unittest.skipUnless(
    os.environ.get("IRIS_TEST_DATABASE") == "1",
    "Set IRIS_TEST_DATABASE=1 to run PostgreSQL integration tests.",
)
class AppointmentConcurrencyTests(unittest.TestCase):
    def test_concurrent_confirmed_appointments_cannot_overlap(self) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        engine = create_database_engine()
        self.addCleanup(engine.dispose)
        schema = "appointment_concurrency_" + uuid4().hex
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            Service.__table__.create(connection)
            with Operations.context(MigrationContext.configure(connection)):
                appointment_migration.upgrade()
            connection.execute(
                Service.__table__.insert().values(
                    id=1, name="Prueba", price=100, currency="UYU", duration_minutes=60
                )
            )

        def drop_test_schema() -> None:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))

        self.addCleanup(drop_test_schema)
        first_inserted = datetime(2030, 1, 5, 13, tzinfo=timezone.utc)
        insert = Appointment.__table__.insert().values(
            service_id=1,
            starts_at=first_inserted,
            ends_at=first_inserted + timedelta(hours=1),
            status="confirmed",
        )
        second_ready = threading.Event()
        second_pid: list[int] = []

        def insert_competing_appointment() -> None:
            with engine.begin() as connection:
                connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                connection.execute(text("SET LOCAL statement_timeout = '10s'"))
                second_pid.append(connection.scalar(text("SELECT pg_backend_pid()")))
                second_ready.set()
                connection.execute(insert)

        with engine.connect() as first_connection, ThreadPoolExecutor(max_workers=1) as pool:
            transaction = first_connection.begin()
            try:
                first_connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                first_connection.execute(insert)
                future = pool.submit(insert_competing_appointment)
                self.assertTrue(second_ready.wait(timeout=5), "Second transaction did not start")

                deadline = time_module.monotonic() + 5
                blocked = False
                while time_module.monotonic() < deadline and not future.done():
                    blocked = bool(
                        first_connection.scalar(
                            text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"),
                            {"pid": second_pid[0]},
                        )
                    )
                    if blocked:
                        break
                    time_module.sleep(0.05)
                self.assertTrue(blocked, "Competing insert was not blocked by the first")
                transaction.commit()
                with self.assertRaises(IntegrityError) as error:
                    future.result(timeout=5)
                self.assertEqual(error.exception.orig.sqlstate, "23P01")
            finally:
                if transaction.is_active:
                    transaction.rollback()


if __name__ == "__main__":
    unittest.main()
