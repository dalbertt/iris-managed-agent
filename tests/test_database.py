import os
import unittest
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import create_database_engine, database_url
from models import Service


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


@unittest.skipUnless(
    os.environ.get("IRIS_TEST_DATABASE") == "1",
    "Set IRIS_TEST_DATABASE=1 to run PostgreSQL integration tests.",
)
class ServiceIntegrationTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
