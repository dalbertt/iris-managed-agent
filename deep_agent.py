from functools import lru_cache
from pathlib import Path

from deepagents import create_deep_agent

from agent_config import MODEL
from middleware.booking_approval import booking_approval_description
from middleware.business_time import BusinessTimeMiddleware
from tools.availability import consultar_disponibilidad
from tools.booking import agendar_cita, preparar_reserva
from tools.knowledge import buscar_conocimiento
from tools.schedule import consultar_horarios
from tools.services import listar_servicios


@lru_cache(maxsize=2)
def get_agent(*, studio_booking: bool = False):
    instructions = Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")
    tools = [buscar_conocimiento, listar_servicios, consultar_horarios, consultar_disponibilidad]
    interrupt_on = None
    if studio_booking:
        tools.extend([preparar_reserva, agendar_cita])
        interrupt_on = {
            "agendar_cita": {
                "allowed_decisions": ["approve", "reject"],
                "description": booking_approval_description,
            }
        }
    return create_deep_agent(
        model=MODEL,
        tools=tools,
        system_prompt=instructions,
        middleware=[BusinessTimeMiddleware()],
        interrupt_on=interrupt_on,
        name="iris-local-api",
    )
