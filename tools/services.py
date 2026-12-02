import json

from langchain.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import create_database_engine
from models import Service


@tool
def listar_servicios() -> str:
    """Consulta los servicios activos del salón, sus precios y duraciones."""
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            services = session.scalars(
                select(Service).where(Service.active.is_(True)).order_by(Service.name)
            ).all()
            return json.dumps(
                [
                    {
                        "id": service.id,
                        "nombre": service.name,
                        "descripcion": service.description,
                        "precio": str(service.price),
                        "moneda": service.currency,
                        "duracion_minutos": service.duration_minutes,
                    }
                    for service in services
                ],
                ensure_ascii=False,
            )
    finally:
        engine.dispose()
