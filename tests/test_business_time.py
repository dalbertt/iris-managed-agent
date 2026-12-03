import os
import socket
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import psycopg
from deepagents import create_deep_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr
from psycopg.errors import QueryCanceled
from sqlalchemy.exc import OperationalError

from deep_agent import get_agent
from middleware.business_time import BusinessTimeMiddleware, business_time_context
from models import BusinessSettings


class RecordingModel(BaseChatModel):
    _received: list[list[BaseMessage]] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "recording-model"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._received.append(messages)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


class BusinessTimeContextTests(unittest.TestCase):
    def test_local_time_is_calculated_again_for_each_call(self) -> None:
        instants = [
            datetime(2030, 1, 2, 2, 30, tzinfo=timezone.utc),
            datetime(2030, 1, 2, 3, 30, tzinfo=timezone.utc),
        ]
        with patch("middleware.business_time.create_database_engine") as create_engine, \
             patch("middleware.business_time.Session") as session, \
             patch("middleware.business_time.utc_now", side_effect=instants):
            session.return_value.__enter__.return_value.get.return_value = BusinessSettings(
                id=1, timezone_name="America/Montevideo"
            )
            first = business_time_context()
            second = business_time_context()

        self.assertIn("2030-01-01T23:30:00-03:00", first)
        self.assertIn("2030-01-02T00:30:00-03:00", second)
        self.assertIn("America/Montevideo", first)
        self.assertEqual(create_engine.call_args_list[0].kwargs, {"connect_timeout": 5})

    def test_connection_failure_logs_and_labels_utc_as_not_local(self) -> None:
        failure = OperationalError("SELECT", {}, psycopg.OperationalError("unavailable"))
        with patch("middleware.business_time.create_database_engine"), \
             patch("middleware.business_time.Session") as session, \
             patch("middleware.business_time.utc_now",
                   return_value=datetime(2030, 1, 2, 2, 30, tzinfo=timezone.utc)):
            session.return_value.__enter__.return_value.get.side_effect = failure
            with self.assertLogs("middleware.business_time", level="WARNING"):
                context = business_time_context()

        self.assertIn("2030-01-02T02:30:00+00:00", context)
        self.assertIn("UTC", context)
        self.assertIn("desconocida", context)
        self.assertIn("no", context.lower())

    def test_real_connection_refusal_provides_utc_fallback(self) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            with patch.dict(os.environ, {
                "IRIS_POSTGRES_HOST": "127.0.0.1",
                "IRIS_POSTGRES_PORT": str(port),
                "IRIS_POSTGRES_PASSWORD": "test",
            }), patch("middleware.business_time.utc_now",
                      return_value=datetime(2030, 1, 2, 2, 30, tzinfo=timezone.utc)):
                started = time.monotonic()
                with self.assertLogs("middleware.business_time", level="WARNING"):
                    context = business_time_context()

        self.assertLess(time.monotonic() - started, 12)
        self.assertIn("2030-01-02T02:30:00+00:00", context)
        self.assertIn("desconocida", context)

    def test_missing_or_invalid_timezone_is_an_error(self) -> None:
        with patch("middleware.business_time.create_database_engine"), \
             patch("middleware.business_time.Session") as session:
            get = session.return_value.__enter__.return_value.get
            for settings in (None, BusinessSettings(id=1, timezone_name="Zona/Inexistente")):
                get.return_value = settings
                with self.subTest(settings=settings):
                    with self.assertRaises(RuntimeError):
                        business_time_context()

    def test_database_query_errors_do_not_fall_back_to_utc(self) -> None:
        failure = OperationalError("SELECT", {}, QueryCanceled())
        with patch("middleware.business_time.create_database_engine"), \
             patch("middleware.business_time.Session") as session:
            session.return_value.__enter__.return_value.get.side_effect = failure
            with self.assertRaises(OperationalError):
                business_time_context()


class BusinessTimeMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_sync_and_async_preserve_prompt_and_refresh_context(self) -> None:
        middleware = BusinessTimeMiddleware()
        original = SystemMessage(content="Instrucciones originales", name="original")
        request = ModelRequest(
            model=FakeListChatModel(responses=["ok"]), messages=[], system_message=original
        )
        response = ModelResponse(result=[AIMessage(content="ok")])
        seen = []

        def handler(updated):
            seen.append(updated)
            return response

        async def async_handler(updated):
            seen.append(updated)
            return response

        with patch("middleware.business_time.business_time_context",
                   side_effect=["fecha primera", "fecha segunda"]):
            self.assertIs(middleware.wrap_model_call(request, handler), response)
            self.assertIs(await middleware.awrap_model_call(request, async_handler), response)

        self.assertEqual(original.content, "Instrucciones originales")
        for updated, expected in zip(seen, ("fecha primera", "fecha segunda")):
            self.assertEqual(updated.system_message.name, "original")
            text = str(updated.system_message.content)
            self.assertIn("Instrucciones originales", text)
            self.assertIn(expected, text)

    async def test_real_deep_agent_composes_middleware_for_sync_and_async_calls(self) -> None:
        model = RecordingModel()
        baseline_model = RecordingModel()
        instructions = Path("instructions.md").read_text(encoding="utf-8")
        baseline = create_deep_agent(model=baseline_model, tools=[], system_prompt=instructions)
        baseline.invoke({"messages": [HumanMessage(content="Hola")]})
        baseline_system = next(
            message for message in baseline_model._received[0]
            if isinstance(message, SystemMessage)
        )
        get_agent.cache_clear()
        try:
            with patch("deep_agent.MODEL", model), \
                 patch("middleware.business_time.business_time_context",
                       side_effect=["fecha primera", "fecha segunda"]):
                agent = get_agent()
                agent.invoke({"messages": [HumanMessage(content="Hola")]})
                await agent.ainvoke({"messages": [HumanMessage(content="Hola")]})
        finally:
            get_agent.cache_clear()

        self.assertEqual(len(model._received), 2)
        for messages, expected in zip(model._received, ("fecha primera", "fecha segunda")):
            system = next(message for message in messages if isinstance(message, SystemMessage))
            self.assertEqual(
                system.content_blocks[:len(baseline_system.content_blocks)],
                baseline_system.content_blocks,
            )
            self.assertIn(expected, str(system.content))


if __name__ == "__main__":
    unittest.main()
