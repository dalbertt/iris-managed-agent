import json
from datetime import date, time

from langchain.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import create_database_engine
from models import (
    BusinessSettings,
    ScheduleException,
    ScheduleExceptionInterval,
    WeeklyHours,
)


WEEKDAY_NAMES = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None

    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("fecha debe tener el formato YYYY-MM-DD.") from exc
    if parsed.isoformat() != value:
        raise ValueError("fecha debe tener el formato YYYY-MM-DD.")
    return parsed


def _format_intervals(rows: list[tuple[time, time]]) -> list[dict[str, str]]:
    return [
        {"abre": opens_at.isoformat(), "cierra": closes_at.isoformat()}
        for opens_at, closes_at in rows
    ]


def _get_weekly_hours(session: Session) -> dict[int, list[tuple[time, time]]]:
    weekly_hours: dict[int, list[tuple[time, time]]] = {
        weekday: [] for weekday in range(1, 8)
    }
    rows = session.scalars(
        select(WeeklyHours).order_by(WeeklyHours.weekday, WeeklyHours.opens_at)
    ).all()
    if not rows:
        raise RuntimeError("No hay horarios semanales configurados en PostgreSQL.")

    for row in rows:
        weekly_hours[row.weekday].append((row.opens_at, row.closes_at))
    return weekly_hours


def _get_exceptions(session: Session) -> dict[date, list[tuple[time, time]]]:
    statement = (
        select(
            ScheduleException.exception_date,
            ScheduleExceptionInterval.opens_at,
            ScheduleExceptionInterval.closes_at,
        )
        .outerjoin(
            ScheduleExceptionInterval,
            ScheduleExceptionInterval.exception_id == ScheduleException.id,
        )
        .order_by(
            ScheduleException.exception_date,
            ScheduleExceptionInterval.opens_at,
        )
    )
    exceptions: dict[date, list[tuple[time, time]]] = {}
    for exception_date, opens_at, closes_at in session.execute(statement):
        intervals = exceptions.setdefault(exception_date, [])
        if opens_at is not None and closes_at is not None:
            intervals.append((opens_at, closes_at))
    return exceptions


def _format_weekly_hours(
    weekly_hours: dict[int, list[tuple[time, time]]],
) -> list[dict[str, object]]:
    return [
        {
            "dia": WEEKDAY_NAMES[weekday - 1],
            "estado": "abierto" if weekly_hours[weekday] else "cerrado",
            "intervalos": _format_intervals(weekly_hours[weekday]),
        }
        for weekday in range(1, 8)
    ]


@tool
def consultar_horarios(fecha: str | None = None) -> str:
    """Consulta el horario semanal o el horario efectivo de una fecha local YYYY-MM-DD."""
    parsed_date = _parse_date(fecha)
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            settings = session.get(BusinessSettings, 1)
            if settings is None:
                raise RuntimeError("No hay configuración horaria del negocio en PostgreSQL.")

            weekly_hours = _get_weekly_hours(session)
            exceptions = _get_exceptions(session)
            if parsed_date is None:
                result = {
                    "zona_horaria": settings.timezone_name,
                    "horario_semanal": _format_weekly_hours(weekly_hours),
                    "excepciones": [
                        {
                            "fecha": exception_date.isoformat(),
                            "dia": WEEKDAY_NAMES[exception_date.isoweekday() - 1],
                            "estado": "abierto" if intervals else "cerrado",
                            "intervalos": _format_intervals(intervals),
                        }
                        for exception_date, intervals in sorted(exceptions.items())
                    ],
                }
            else:
                intervals = exceptions.get(
                    parsed_date,
                    weekly_hours[parsed_date.isoweekday()],
                )
                result = {
                    "zona_horaria": settings.timezone_name,
                    "fecha": parsed_date.isoformat(),
                    "dia": WEEKDAY_NAMES[parsed_date.isoweekday() - 1],
                    "estado": "abierto" if intervals else "cerrado",
                    "origen": (
                        "excepcion"
                        if parsed_date in exceptions
                        else "horario_semanal"
                    ),
                    "intervalos": _format_intervals(intervals),
                }
            return json.dumps(result, ensure_ascii=False)
    finally:
        engine.dispose()
