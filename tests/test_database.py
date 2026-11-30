import os
import json
import unittest
from contextlib import nullcontext
from datetime import date, time
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from deep_agent import get_agent
from database import create_database_engine, database_url
from models import (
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
from tools.schedule import consultar_horarios
from tools.services import listar_servicios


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


if __name__ == "__main__":
    unittest.main()
