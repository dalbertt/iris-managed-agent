import json
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import TypedDict
from zoneinfo import ZoneInfo

from langchain.tools import tool
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from business_time import business_timezone, utc_now as _utc_now
from database import create_database_engine
from models import Appointment, BusinessSettings, Service
from tools.schedule import _get_exceptions, _get_weekly_hours, _parse_date


def _local_to_utc(value: datetime, zone: ZoneInfo) -> datetime:
    instants = set()
    for fold in (0, 1):
        instant = value.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == value:
            instants.add(instant)
    if len(instants) != 1:
        raise ValueError(f"La hora local {value.isoformat()} es ambigua o inexistente.")
    return instants.pop()


def _check_intervals(intervals: list[tuple[time, time]]) -> None:
    previous_end: time | None = None
    for opens_at, closes_at in intervals:
        if opens_at >= closes_at or (previous_end is not None and opens_at < previous_end):
            raise RuntimeError("La configuración de horarios contiene franjas inválidas o solapadas.")
        previous_end = closes_at


class AvailabilityResult(TypedDict):
    servicio_id: int
    servicio: str
    duracion_minutos: int
    zona_horaria: str
    inicio: str
    fin: str
    no_reserva: bool
    disponible: bool
    motivo: str


def _parse_request(servicio_id: int, fecha: str, hora: str) -> tuple[date, time]:
    parsed_date = _parse_date(fecha)
    if parsed_date is None or servicio_id <= 0:
        raise ValueError("Se requiere una fecha y un identificador de servicio válido.")
    if not re.fullmatch(r"[0-9]{2}:[0-9]{2}", hora):
        raise ValueError("La hora debe tener el formato HH:MM.")
    try:
        parsed_time = time.fromisoformat(hora)
    except ValueError as exc:
        raise ValueError("La hora debe ser válida y tener el formato HH:MM.") from exc
    return parsed_date, parsed_time


def _availability(
    session: Session, servicio_id: int, parsed_date: date, parsed_time: time, now: datetime
) -> AvailabilityResult:
    settings = session.get(BusinessSettings, 1)
    if settings is None:
        raise RuntimeError("No hay configuración horaria del negocio en PostgreSQL.")
    zone = business_timezone(settings.timezone_name)

    service = session.get(Service, servicio_id)
    if service is None or not service.active:
        raise ValueError("El servicio solicitado no existe o no está activo.")

    weekly_hours = _get_weekly_hours(session)
    exceptions = _get_exceptions(session)
    for intervals in (*weekly_hours.values(), *exceptions.values()):
        _check_intervals(intervals)

    local_now = now.astimezone(zone)
    start = _local_to_utc(datetime.combine(parsed_date, parsed_time), zone)
    end = start + timedelta(minutes=service.duration_minutes)
    if start <= now:
        reason = "inicio_no_futuro"
    elif parsed_date > local_now.date() + timedelta(days=30):
        reason = "fuera_del_horizonte"
    else:
        intervals = exceptions.get(parsed_date, weekly_hours[parsed_date.isoweekday()])
        fits = False
        for opens_at, closes_at in intervals:
            opens = _local_to_utc(datetime.combine(parsed_date, opens_at), zone)
            closes = _local_to_utc(datetime.combine(parsed_date, closes_at), zone)
            if opens <= start and end <= closes:
                fits = True
                break
        if not fits:
            reason = "fuera_del_horario"
        else:
            occupied = session.scalar(
                select(
                    exists().where(
                        Appointment.status == "confirmed",
                        Appointment.starts_at < end,
                        Appointment.ends_at > start,
                    )
                )
            )
            reason = "ocupado" if occupied else "disponible"

    return {
        "servicio_id": service.id,
        "servicio": service.name,
        "duracion_minutos": service.duration_minutes,
        "zona_horaria": settings.timezone_name,
        "inicio": start.astimezone(zone).isoformat(),
        "fin": end.astimezone(zone).isoformat(),
        "no_reserva": True,
        "disponible": reason == "disponible",
        "motivo": reason,
    }


@tool
def consultar_disponibilidad(servicio_id: int, fecha: str, hora: str) -> str:
    """Comprueba un inicio para un servicio: fecha YYYY-MM-DD y hora local HH:MM.

    El resultado no reserva ni garantiza que el horario siga libre.
    """
    parsed_date, parsed_time = _parse_request(servicio_id, fecha, hora)
    engine = create_database_engine()
    try:
        with Session(engine.execution_options(isolation_level="REPEATABLE READ")) as session:
            result = _availability(session, servicio_id, parsed_date, parsed_time, _utc_now())
            return json.dumps(result, ensure_ascii=False)
    finally:
        engine.dispose()
