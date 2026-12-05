import json
import logging
import os
import re
from http.client import HTTPException
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models import NotificationEvent


logger = logging.getLogger(__name__)
DeliveryStatus = Literal["sent", "failed", "unknown"]


def send_telegram(message: str) -> tuple[DeliveryStatus, str | None]:
    token = os.environ.get("IRIS_TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("IRIS_TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return "failed", "missing_configuration"
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        return "failed", "invalid_configuration"

    request = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            data = json.loads(response.read())
    except HTTPError as exc:
        if 400 <= exc.code < 500:
            return "failed", f"telegram_http_{exc.code}"
        return "unknown", f"telegram_http_{exc.code}"
    except (URLError, TimeoutError, OSError, HTTPException):
        return "unknown", "network_error"
    except (json.JSONDecodeError, UnicodeDecodeError):
        return "unknown", "invalid_response"

    if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
        return "unknown", "invalid_response"
    if not data["ok"]:
        return "failed", "telegram_rejected"
    result = data.get("result")
    if not isinstance(result, dict) or type(result.get("message_id")) is not int:
        return "unknown", "invalid_response"
    return "sent", None


def send_notification(engine: Engine, event_id: int) -> str:
    try:
        with Session(engine) as session, session.begin():
            message = session.scalar(
                update(NotificationEvent)
                .where(NotificationEvent.id == event_id, NotificationEvent.status == "pending")
                .values(status="sending")
                .returning(NotificationEvent.message)
            )
        if message is None:
            with Session(engine) as session:
                status = session.scalar(
                    select(NotificationEvent.status).where(NotificationEvent.id == event_id)
                )
            if status is None:
                logger.error("No existe el evento de notificación %s.", event_id)
                return "unknown"
            return status

        status, error_code = send_telegram(message)
        with Session(engine) as session, session.begin():
            session.execute(
                update(NotificationEvent).where(NotificationEvent.id == event_id)
                .values(status=status, error_code=error_code)
            )
        if status != "sent":
            logger.warning("Notificación %s: %s (%s).", event_id, status, error_code)
        return status
    except SQLAlchemyError:
        logger.error("No se pudo actualizar el evento de notificación %s.", event_id)
        return "unknown"
