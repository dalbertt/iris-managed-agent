from datetime import time

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from database import create_database_engine
from models import BusinessSettings, WeeklyHours


BUSINESS_TIMEZONE = "America/Montevideo"
DEMO_WEEKLY_HOURS = (
    {"weekday": 1, "opens_at": time(10), "closes_at": time(19)},
    {"weekday": 2, "opens_at": time(10), "closes_at": time(19)},
    {"weekday": 3, "opens_at": time(10), "closes_at": time(19)},
    {"weekday": 4, "opens_at": time(10), "closes_at": time(19)},
    {"weekday": 5, "opens_at": time(10), "closes_at": time(19)},
    {"weekday": 6, "opens_at": time(10), "closes_at": time(14)},
)


def seed_business_schedule(session: Session) -> int:
    session.execute(text("LOCK TABLE business_settings, weekly_hours IN EXCLUSIVE MODE"))
    has_settings = session.scalar(select(exists().select_from(BusinessSettings)))
    has_hours = session.scalar(select(exists().select_from(WeeklyHours)))
    if has_settings or has_hours:
        raise RuntimeError(
            "La configuración horaria no está vacía; no se modificaron los datos existentes."
        )

    session.add(BusinessSettings(id=1, timezone_name=BUSINESS_TIMEZONE))
    session.add_all(WeeklyHours(**values) for values in DEMO_WEEKLY_HOURS)
    session.flush()
    return len(DEMO_WEEKLY_HOURS)


def main() -> None:
    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            count = seed_business_schedule(session)
        print(
            f"Configuración horaria cargada: {BUSINESS_TIMEZONE}; "
            f"franjas semanales: {count}."
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
