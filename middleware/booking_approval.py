import json

from langchain.agents.middleware import AgentState
from langchain_core.messages import ToolMessage
from langchain_core.messages.tool import ToolCall
from langgraph.runtime import Runtime


def booking_approval_description(
    tool_call: ToolCall, state: AgentState, runtime: Runtime
) -> str:
    proposal_id = tool_call["args"].get("propuesta_id")
    if not isinstance(proposal_id, str):
        raise ValueError("Se necesita un identificador de propuesta válido para confirmar.")

    for message in reversed(state["messages"]):
        if (
            not isinstance(message, ToolMessage)
            or message.name != "preparar_reserva"
            or message.status != "success"
            or not isinstance(message.content, str)
        ):
            continue
        try:
            preview = json.loads(message.content)
        except json.JSONDecodeError as exc:
            raise RuntimeError("La propuesta preparada contiene datos inválidos.") from exc
        if not isinstance(preview, dict) or preview.get("propuesta_id") != proposal_id:
            continue
        fields = ("servicio", "inicio", "fin", "zona_horaria", "vence")
        if (
            any(not isinstance(preview.get(field), str) for field in fields)
            or not isinstance(preview.get("duracion_minutos"), int)
            or preview.get("no_reserva") is not True
        ):
            raise RuntimeError("La propuesta preparada está incompleta.")
        return (
            "Confirma la cita propuesta (todavía no está reservada):\n"
            f"Servicio: {preview['servicio']}\n"
            f"Inicio: {preview['inicio']}\n"
            f"Fin: {preview['fin']}\n"
            f"Duración: {preview['duracion_minutos']} minutos\n"
            f"Zona horaria: {preview['zona_horaria']}\n"
            f"Propuesta válida hasta: {preview['vence']}"
        )
    raise ValueError("No hay una propuesta preparada en esta conversación para confirmar.")
