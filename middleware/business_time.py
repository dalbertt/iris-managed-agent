import asyncio
import logging
from collections.abc import Awaitable, Callable

import psycopg
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from business_time import business_timezone, utc_now
from database import create_database_engine
from models import BusinessSettings


logger = logging.getLogger(__name__)


def business_time_context() -> str:
    engine = create_database_engine(connect_timeout=5)
    try:
        try:
            with Session(engine) as session:
                settings = session.get(BusinessSettings, 1)
                if settings is None:
                    raise RuntimeError("No hay configuración horaria del negocio en PostgreSQL.")
                timezone_name = settings.timezone_name
        except OperationalError as exc:
            if not isinstance(exc.orig, psycopg.OperationalError):
                raise
            sqlstate = exc.orig.sqlstate
            if sqlstate is not None and not (
                sqlstate.startswith("08") or sqlstate in {"57P01", "57P02", "57P03"}
            ):
                raise
            logger.warning(
                "No se pudo consultar la zona horaria del negocio (SQLSTATE: %s).",
                sqlstate or "no disponible",
            )
            return (
                f"Hora actual UTC: {utc_now().isoformat()}. La zona horaria del negocio es "
                "desconocida. No uses UTC como hora local ni resuelvas fechas relativas del negocio."
            )

        zone = business_timezone(timezone_name)
        local_now = utc_now().astimezone(zone)
        return f"Fecha y hora actual del negocio: {local_now.isoformat()}. Zona horaria: {timezone_name}."
    finally:
        engine.dispose()


def _with_context(request: ModelRequest, context: str) -> ModelRequest:
    original = request.system_message
    content = list(original.content_blocks) if original is not None else []
    content.append({"type": "text", "text": context})
    system_message = (
        original.model_copy(update={"content": content})
        if original is not None
        else SystemMessage(content=content)
    )
    return request.override(system_message=system_message)


class BusinessTimeMiddleware(AgentMiddleware):
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        return handler(_with_context(request, business_time_context()))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        context = await asyncio.to_thread(business_time_context)
        return await handler(_with_context(request, context))
