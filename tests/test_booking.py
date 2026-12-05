import importlib
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from deepagents import create_deep_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import booking
from booking import confirm_booking, prepare_booking
from database import create_database_engine, database_url
from middleware.booking_approval import booking_approval_description
from models import (
    Appointment,
    BusinessSettings,
    BookingProposal,
    NotificationEvent,
    ScheduleException,
    ScheduleExceptionInterval,
    Service,
    WeeklyHours,
)
from tools.booking import agendar_cita, preparar_reserva


class BookingModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class BookingApprovalTests(unittest.TestCase):
    def test_approval_and_rejection_gate_real_tools(self) -> None:
        proposal_id = "00000000-0000-0000-0000-000000000001"
        preview = {
            "propuesta_id": proposal_id, "servicio": "Servicio demo",
            "duracion_minutos": 60, "zona_horaria": "America/Montevideo",
            "inicio": "2030-01-03T10:00:00-03:00",
            "fin": "2030-01-03T11:00:00-03:00",
            "vence": "2030-01-02T12:15:00+00:00", "no_reserva": True,
        }
        for decision in ("approve", "reject"):
            with self.subTest(decision=decision):
                model = BookingModel(responses=[
                    AIMessage(content="", tool_calls=[{
                        "name": "preparar_reserva",
                        "args": {"servicio_id": 1, "fecha": "2030-01-03", "hora": "10:00"},
                        "id": "prepare-1",
                    }]),
                    AIMessage(content="", tool_calls=[{
                        "name": "agendar_cita", "args": {"propuesta_id": proposal_id},
                        "id": "book-1",
                    }]),
                    AIMessage(content="Terminado"),
                ])
                agent = create_deep_agent(
                    model=model, tools=[preparar_reserva, agendar_cita],
                    interrupt_on={"agendar_cita": {
                        "allowed_decisions": ["approve", "reject"],
                        "description": booking_approval_description,
                    }},
                    checkpointer=InMemorySaver(),
                )
                config = {"configurable": {"thread_id": decision}}
                with patch("tools.booking.create_database_engine"), \
                     patch("tools.booking.Session"), \
                     patch("tools.booking.prepare_booking", return_value=preview), \
                     patch("tools.booking.confirm_booking",
                           return_value={"estado": "confirmada", "cita_id": 1}) as confirm:
                    paused = agent.invoke({"messages": [HumanMessage(content="Reservar")]}, config)
                    confirm.assert_not_called()
                    request = paused["__interrupt__"][0].value["action_requests"][0]
                    self.assertIn("Servicio demo", request["description"])
                    self.assertIn("2030-01-03T11:00:00-03:00", request["description"])
                    agent.invoke(Command(resume={"decisions": [{"type": decision}]}), config)
                    self.assertEqual(confirm.call_count, 1 if decision == "approve" else 0)

    def test_booking_without_prepared_preview_cannot_be_approved(self) -> None:
        model = BookingModel(responses=[AIMessage(content="", tool_calls=[{
            "name": "agendar_cita",
            "args": {"propuesta_id": "00000000-0000-0000-0000-000000000001"},
            "id": "book-1",
        }])])
        agent = create_deep_agent(
            model=model, tools=[agendar_cita],
            interrupt_on={"agendar_cita": {
                "allowed_decisions": ["approve", "reject"],
                "description": booking_approval_description,
            }},
            checkpointer=InMemorySaver(),
        )
        with patch("tools.booking.confirm_booking") as confirm:
            with self.assertRaisesRegex(ValueError, "No hay una propuesta preparada"):
                agent.invoke(
                    {"messages": [HumanMessage(content="Reservar")]},
                    {"configurable": {"thread_id": "missing-preview"}},
                )
        confirm.assert_not_called()


@unittest.skipUnless(
    os.environ.get("IRIS_TEST_DATABASE") == "1",
    "Set IRIS_TEST_DATABASE=1 to run PostgreSQL integration tests.",
)
class BookingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine()
        self.addCleanup(self.engine.dispose)
        self.connection = self.engine.connect()
        self.addCleanup(self.connection.close)
        self.transaction = self.connection.begin()
        self.addCleanup(self.transaction.rollback)
        schema = "booking_test_" + uuid4().hex
        self.connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        Service.__table__.create(self.connection)
        for table in (
            BusinessSettings.__table__, WeeklyHours.__table__,
            ScheduleException.__table__, ScheduleExceptionInterval.__table__,
        ):
            table.create(self.connection)
        with Operations.context(MigrationContext.configure(self.connection)):
            importlib.import_module(
                "migrations.versions.5b91e2d4a7c3_create_appointments_table"
            ).upgrade()
            importlib.import_module(
                "migrations.versions.19d7f0ab2c41_create_booking_proposals"
            ).upgrade()
            importlib.import_module(
                "migrations.versions.2f38d61a0c9b_create_notification_events"
            ).upgrade()
        self.session = Session(bind=self.connection)
        self.addCleanup(self.session.close)
        self.session.add_all([
            BusinessSettings(id=1, timezone_name="America/Montevideo"),
            Service(id=1, name="Servicio demo", price=100, currency="UYU", duration_minutes=60),
            WeeklyHours(weekday=4, opens_at=time(10), closes_at=time(19)),
        ])
        self.session.flush()
        self.now = datetime(2030, 1, 2, 12, 0, tzinfo=timezone.utc)

    def test_prepare_confirm_and_retry_once(self) -> None:
        proposal = prepare_booking(self.session, 1, "2030-01-03", "10:00", self.now)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Appointment)), 0)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(NotificationEvent)), 0)
        self.assertEqual(proposal["servicio"], "Servicio demo")
        self.assertEqual(proposal["duracion_minutos"], 60)
        self.assertEqual(proposal["vence"], (self.now + timedelta(minutes=15)).isoformat())

        result = confirm_booking(self.session, proposal["propuesta_id"], self.now)
        retry = confirm_booking(
            self.session, proposal["propuesta_id"], self.now + timedelta(minutes=20)
        )
        self.assertEqual(result["estado"], "confirmada")
        self.assertEqual(result["cita_id"], retry["cita_id"])
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Appointment)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(NotificationEvent)), 1)
        event = self.session.scalar(select(NotificationEvent))
        self.assertEqual(event.appointment_id, result["cita_id"])
        self.assertEqual(event.status, "pending")

    def test_expired_changed_or_occupied_proposal_does_not_create_appointment(self) -> None:
        first = prepare_booking(self.session, 1, "2030-01-03", "10:00", self.now)
        expired = confirm_booking(
            self.session, first["propuesta_id"], self.now + timedelta(minutes=15)
        )
        self.assertEqual(expired["motivo"], "propuesta_vencida")

        second = prepare_booking(self.session, 1, "2030-01-03", "11:00", self.now)
        service = self.session.get(Service, 1)
        service.duration_minutes = 30
        self.session.flush()
        self.assertEqual(
            confirm_booking(self.session, second["propuesta_id"], self.now)["motivo"],
            "datos_cambiados",
        )

        service.duration_minutes = 60
        self.session.flush()
        third = prepare_booking(self.session, 1, "2030-01-03", "12:00", self.now)
        self.session.add(Appointment(
            service_id=1,
            starts_at=datetime(2030, 1, 3, 15, tzinfo=timezone.utc),
            ends_at=datetime(2030, 1, 3, 16, tzinfo=timezone.utc),
            status="confirmed",
        ))
        self.session.flush()
        self.assertEqual(
            confirm_booking(self.session, third["propuesta_id"], self.now)["motivo"],
            "ocupado",
        )
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Appointment)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(NotificationEvent)), 0)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(BookingProposal)), 3)

    def test_booking_and_notification_roll_back_together(self) -> None:
        proposal = prepare_booking(self.session, 1, "2030-01-03", "10:00", self.now)
        with self.assertRaisesRegex(RuntimeError, "fallo simulado"):
            with self.session.begin_nested():
                confirm_booking(self.session, proposal["propuesta_id"], self.now)
                raise RuntimeError("fallo simulado")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Appointment)), 0)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(NotificationEvent)), 0)


@unittest.skipUnless(
    os.environ.get("IRIS_TEST_DATABASE") == "1",
    "Set IRIS_TEST_DATABASE=1 to run PostgreSQL integration tests.",
)
class BookingConcurrencyTests(unittest.TestCase):
    def test_competing_approved_proposals_create_only_one_appointment(self) -> None:
        schema = "booking_race_" + uuid4().hex
        admin = create_database_engine()
        self.addCleanup(admin.dispose)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            for table in (
                Service.__table__, BusinessSettings.__table__, WeeklyHours.__table__,
                ScheduleException.__table__, ScheduleExceptionInterval.__table__,
            ):
                table.create(connection)
            with Operations.context(MigrationContext.configure(connection)):
                importlib.import_module(
                    "migrations.versions.5b91e2d4a7c3_create_appointments_table"
                ).upgrade()
                importlib.import_module(
                    "migrations.versions.19d7f0ab2c41_create_booking_proposals"
                ).upgrade()
                importlib.import_module(
                    "migrations.versions.2f38d61a0c9b_create_notification_events"
                ).upgrade()
            connection.execute(BusinessSettings.__table__.insert().values(
                id=1, timezone_name="America/Montevideo"
            ))
            connection.execute(Service.__table__.insert().values(
                id=1, name="Servicio demo", price=100, currency="UYU", duration_minutes=60
            ))
            connection.execute(WeeklyHours.__table__.insert().values(
                weekday=4, opens_at=time(10), closes_at=time(19)
            ))

        def drop_schema() -> None:
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))

        self.addCleanup(drop_schema)

        def isolated_engine():
            return create_engine(
                database_url(), connect_args={"options": f"-csearch_path={schema}"}
            )

        now = datetime(2030, 1, 2, 12, 0, tzinfo=timezone.utc)
        engine = isolated_engine()
        try:
            with Session(engine) as session, session.begin():
                proposals = [
                    prepare_booking(session, 1, "2030-01-03", "10:00", now)
                    for _ in range(2)
                ]
        finally:
            engine.dispose()

        barrier = threading.Barrier(2)
        call_lock = threading.Lock()
        call_count = 0
        original_availability = booking._availability

        def synchronized_availability(*args, **kwargs):
            nonlocal call_count
            result = original_availability(*args, **kwargs)
            with call_lock:
                call_count += 1
                wait = call_count <= 2
            if wait:
                barrier.wait(timeout=10)
            return result

        with patch("tools.booking.create_database_engine", side_effect=isolated_engine), \
             patch("booking.utc_now", return_value=now), \
             patch("booking._availability", side_effect=synchronized_availability), \
             patch("notifications.send_telegram", return_value=("sent", None)) as send, \
             ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(agendar_cita.invoke, {"propuesta_id": item["propuesta_id"]})
                for item in proposals
            ]
            results = [json.loads(future.result(timeout=15)) for future in futures]
            successful_index = next(
                index for index, result in enumerate(results) if result["estado"] == "confirmada"
            )
            retry = json.loads(agendar_cita.invoke({
                "propuesta_id": proposals[successful_index]["propuesta_id"]
            }))
            self.assertEqual(retry["notificacion"], "sent")
            send.assert_called_once()
            engine = isolated_engine()
            try:
                with Session(engine) as session, session.begin():
                    uncertain = prepare_booking(session, 1, "2030-01-03", "11:00", now)
            finally:
                engine.dispose()
            send.return_value = ("unknown", "network_error")
            with self.assertLogs("notifications", level="WARNING"):
                timeout_result = json.loads(agendar_cita.invoke({
                    "propuesta_id": uncertain["propuesta_id"]
                }))
            self.assertEqual(timeout_result["estado"], "confirmada")
            self.assertEqual(timeout_result["notificacion"], "unknown")
            self.assertEqual(
                json.loads(agendar_cita.invoke({
                    "propuesta_id": uncertain["propuesta_id"]
                }))["notificacion"],
                "unknown",
            )
            self.assertEqual(send.call_count, 2)

            engine = isolated_engine()
            try:
                with Session(engine) as session, session.begin():
                    failed = prepare_booking(session, 1, "2030-01-03", "12:00", now)
                    db_error = prepare_booking(session, 1, "2030-01-03", "13:00", now)
            finally:
                engine.dispose()
            send.return_value = ("failed", "missing_configuration")
            with self.assertLogs("notifications", level="WARNING"):
                failure_result = json.loads(agendar_cita.invoke({
                    "propuesta_id": failed["propuesta_id"]
                }))
            self.assertEqual(failure_result["estado"], "confirmada")
            self.assertEqual(failure_result["notificacion"], "failed")

            with patch("notifications.Session", side_effect=OperationalError(
                "sentencia con secreto", {}, Exception("secreto")
            )), self.assertLogs("notifications", level="ERROR") as logs:
                error_result = json.loads(agendar_cita.invoke({
                    "propuesta_id": db_error["propuesta_id"]
                }))
            self.assertEqual(error_result["estado"], "confirmada")
            self.assertEqual(error_result["notificacion"], "unknown")
            self.assertNotIn("secreto", " ".join(logs.output))
            self.assertEqual(
                json.loads(agendar_cita.invoke({
                    "propuesta_id": db_error["propuesta_id"]
                }))["notificacion"],
                "pending",
            )
            self.assertEqual(send.call_count, 3)

        self.assertEqual(sorted(result["estado"] for result in results), ["confirmada", "rechazada"])
        rejected = next(result for result in results if result["estado"] == "rechazada")
        confirmed = next(result for result in results if result["estado"] == "confirmada")
        self.assertEqual(confirmed["notificacion"], "sent")
        self.assertEqual(rejected["motivo"], "ocupado")
        engine = isolated_engine()
        try:
            with Session(engine) as session:
                self.assertEqual(session.scalar(select(func.count()).select_from(Appointment)), 4)
                self.assertEqual(session.scalar(select(func.count()).select_from(NotificationEvent)), 4)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
