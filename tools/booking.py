import json
import logging

from langchain.tools import tool
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from booking import confirm_booking, prepare_booking
from business_time import utc_now
from database import create_database_engine
from notifications import send_notification


logger = logging.getLogger(__name__)


@tool
def preparar_reserva(servicio_id: int, fecha: str, hora: str) -> str:
    """Prepara una propuesta sin reservar para servicio, fecha local y hora local."""
    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            result = prepare_booking(session, servicio_id, fecha, hora, utc_now())
        return json.dumps(result, ensure_ascii=False)
    finally:
        engine.dispose()


@tool
def agendar_cita(propuesta_id: str) -> str:
    """Confirma una propuesta después de la aprobación explícita en Studio."""
    engine = create_database_engine()
    try:
        for attempt in range(2):
            try:
                with Session(engine) as session, session.begin():
                    result = confirm_booking(session, propuesta_id)
            except IntegrityError as exc:
                diagnostic = getattr(exc.orig, "diag", None)
                if (
                    getattr(exc.orig, "sqlstate", None) != "23P01"
                    or getattr(diagnostic, "constraint_name", None)
                    != "ex_appointments_confirmed_no_overlap"
                ):
                    raise
                return json.dumps({"estado": "rechazada", "motivo": "ocupado"})
            except OperationalError as exc:
                if getattr(exc.orig, "sqlstate", None) != "40P01" or attempt:
                    raise
                logger.warning("Interbloqueo al agendar; se reintentará la transacción.")
                continue
            event_id = result.pop("notificacion_id", None)
            if event_id is not None:
                result["notificacion"] = send_notification(engine, event_id)
            return json.dumps(result, ensure_ascii=False)
        raise RuntimeError("No se pudo completar la reserva.")
    finally:
        engine.dispose()
