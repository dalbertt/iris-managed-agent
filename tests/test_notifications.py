import io
import json
import unittest
from http.client import IncompleteRead
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from notifications import send_telegram


class TelegramTests(unittest.TestCase):
    def test_success_and_failure_responses(self) -> None:
        with patch.dict("os.environ", {"IRIS_TELEGRAM_BOT_TOKEN": "123:fake-token",
                                       "IRIS_TELEGRAM_CHAT_ID": "123"}), \
             patch("notifications.urlopen") as send:
            response = send.return_value.__enter__.return_value
            response.read.return_value = b'{"ok": true, "result": {"message_id": 1}}'
            self.assertEqual(send_telegram("Una cita"), ("sent", None))
            request = send.call_args.args[0]
            self.assertEqual(json.loads(request.data), {"chat_id": "123", "text": "Una cita"})
            self.assertEqual(send.call_args.kwargs["timeout"], 5)

            send.side_effect = HTTPError("https://example.invalid", 403, "error", {}, io.BytesIO())
            self.assertEqual(send_telegram("Una cita"), ("failed", "telegram_http_403"))

            send.side_effect = URLError(TimeoutError("fake-token"))
            self.assertEqual(send_telegram("Una cita"), ("unknown", "network_error"))
            send.side_effect = None
            response.read.return_value = b'{"ok": true}'
            self.assertEqual(send_telegram("Una cita"), ("unknown", "invalid_response"))

            response.read.side_effect = IncompleteRead(b'{"ok":')
            self.assertEqual(send_telegram("Una cita"), ("unknown", "network_error"))

    def test_missing_configuration_is_reported_without_request(self) -> None:
        with patch.dict("os.environ", {}, clear=True), patch("notifications.urlopen") as send:
            self.assertEqual(send_telegram("Una cita"), ("failed", "missing_configuration"))
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
