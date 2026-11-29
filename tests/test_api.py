import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from api import app


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_chat_returns_agent_reply(self) -> None:
        with patch("api.get_agent") as get_agent:
            get_agent.return_value.ainvoke = AsyncMock(
                return_value={"messages": [AIMessage(content="Abre el sábado.")]}
            )
            response = self.client.post("/chat", json={"message": "  ¿Horario?  "})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"reply": "Abre el sábado."})
        args, kwargs = get_agent.return_value.ainvoke.await_args
        self.assertEqual(args[0]["messages"], [HumanMessage(content="¿Horario?")])
        self.assertEqual(kwargs["config"]["recursion_limit"], 25)

    def test_invalid_messages_do_not_invoke_agent(self) -> None:
        with patch("api.get_agent") as get_agent:
            for message in ("   ", "a" * 2001):
                with self.subTest(message=message[:10]):
                    response = self.client.post("/chat", json={"message": message})
                    self.assertEqual(response.status_code, 422)
            get_agent.assert_not_called()

    def test_agent_failure_is_not_reported_as_success(self) -> None:
        with patch("api.get_agent") as get_agent:
            get_agent.return_value.ainvoke = AsyncMock(side_effect=RuntimeError("fallo"))
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post("/chat", json={"message": "Hola"})
        self.assertEqual(response.status_code, 500)

    def test_missing_text_response_is_an_error(self) -> None:
        with patch("api.get_agent") as get_agent:
            get_agent.return_value.ainvoke = AsyncMock(
                return_value={"messages": [AIMessage(content="")]}
            )
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post("/chat", json={"message": "Hola"})
        self.assertEqual(response.status_code, 500)


if __name__ == "__main__":
    unittest.main()
