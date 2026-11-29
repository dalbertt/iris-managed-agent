from decimal import Decimal

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from database import create_database_engine
from models import Service


DEMO_SERVICES = (
    {
        "name": "Manicura clásica",
        "price": Decimal("300.00"),
        "currency": "UYU",
        "duration_minutes": 45,
    },
    {
        "name": "Manicura semipermanente",
        "price": Decimal("450.00"),
        "currency": "UYU",
        "duration_minutes": 60,
    },
    {
        "name": "Retiro de esmalte semipermanente",
        "price": Decimal("150.00"),
        "currency": "UYU",
        "duration_minutes": 20,
    },
)


def seed_services(session: Session) -> int:
    session.execute(text("LOCK TABLE services IN EXCLUSIVE MODE"))
    if session.scalar(select(exists().select_from(Service))):
        raise RuntimeError(
            "La tabla de servicios no está vacía; no se modificaron los datos existentes."
        )

    session.add_all(Service(**values) for values in DEMO_SERVICES)
    session.flush()
    return len(DEMO_SERVICES)


def main() -> None:
    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            count = seed_services(session)
        print(f"Servicios ficticios cargados: {count}.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
