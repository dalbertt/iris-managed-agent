from datetime import datetime, timedelta
from typing import NotRequired, TypedDict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from business_time import business_timezone, utc_now
from models import Appointment, BookingProposal, BusinessSettings, NotificationEvent, Service
from tools.availability import _availability, _parse_request


class BookingPreview(TypedDict):
    propuesta_id: str
    servicio: str
    duracion_minutos: int
    zona_horaria: str
    inicio: str
    fin: str
    vence: str
    no_reserva: bool


class BookingResult(TypedDict):
    estado: str
    cita_id: NotRequired[int]
    motivo: NotRequired[str]
    notificacion_id: NotRequired[int]
    notificacion: NotRequired[str]


def proposal_preview(proposal: BookingProposal) -> BookingPreview:
    zone = business_timezone(proposal.timezone_name)
    return {
        "propuesta_id": str(proposal.id),
        "servicio": proposal.service_name,
        "duracion_minutos": proposal.duration_minutes,
        "zona_horaria": proposal.timezone_name,
        "inicio": proposal.starts_at.astimezone(zone).isoformat(),
        "fin": proposal.ends_at.astimezone(zone).isoformat(),
        "vence": proposal.expires_at.isoformat(),
        "no_reserva": True,
    }


def prepare_booking(
    session: Session, service_id: int, date: str, time: str, now: datetime
) -> BookingPreview:
    parsed_date, parsed_time = _parse_request(service_id, date, time)
    availability = _availability(session, service_id, parsed_date, parsed_time, now)
    if not availability["disponible"]:
        raise ValueError(f"La franja no está disponible: {availability['motivo']}.")

    proposal = BookingProposal(
        service_id=service_id,
        service_name=availability["servicio"],
        duration_minutes=availability["duracion_minutos"],
        timezone_name=availability["zona_horaria"],
        starts_at=datetime.fromisoformat(availability["inicio"]),
        ends_at=datetime.fromisoformat(availability["fin"]),
        expires_at=now + timedelta(minutes=15),
    )
    session.add(proposal)
    session.flush()
    return proposal_preview(proposal)


def confirm_booking(
    session: Session, proposal_id: str, now: datetime | None = None
) -> BookingResult:
    try:
        parsed_id = UUID(proposal_id)
    except ValueError as exc:
        raise ValueError("El identificador de propuesta no es válido.") from exc

    proposal = session.scalar(
        select(BookingProposal).where(BookingProposal.id == parsed_id).with_for_update()
    )
    if proposal is None:
        raise ValueError("La propuesta no existe.")
    if proposal.appointment_id is not None:
        event = session.scalar(
            select(NotificationEvent).where(
                NotificationEvent.appointment_id == proposal.appointment_id
            )
        )
        return {
            "estado": "confirmada",
            "cita_id": proposal.appointment_id,
            "notificacion": event.status if event is not None else "no_registrada",
        }
    if now is None:
        now = utc_now()
    if now >= proposal.expires_at:
        return {"estado": "rechazada", "motivo": "propuesta_vencida"}

    settings = session.get(BusinessSettings, 1)
    if settings is None:
        raise RuntimeError("No hay configuración horaria del negocio en PostgreSQL.")
    service = session.get(Service, proposal.service_id)
    if (
        service is None or not service.active or service.name != proposal.service_name
        or service.duration_minutes != proposal.duration_minutes
        or settings.timezone_name != proposal.timezone_name
    ):
        return {"estado": "rechazada", "motivo": "datos_cambiados"}

    local_start = proposal.starts_at.astimezone(business_timezone(proposal.timezone_name))
    availability = _availability(
        session, proposal.service_id, local_start.date(), local_start.time(), now
    )
    if (
        datetime.fromisoformat(availability["inicio"]) != proposal.starts_at
        or datetime.fromisoformat(availability["fin"]) != proposal.ends_at
    ):
        return {"estado": "rechazada", "motivo": "datos_cambiados"}
    if not availability["disponible"]:
        return {"estado": "rechazada", "motivo": availability["motivo"]}

    appointment = Appointment(
        service_id=proposal.service_id,
        starts_at=proposal.starts_at,
        ends_at=proposal.ends_at,
        status="confirmed",
    )
    session.add(appointment)
    session.flush()
    proposal.appointment_id = appointment.id
    local_end = proposal.ends_at.astimezone(business_timezone(proposal.timezone_name))
    event = NotificationEvent(
        appointment_id=appointment.id,
        message=(
            f"Nueva cita #{appointment.id}\n"
            f"Servicio: {proposal.service_name}\n"
            f"Inicio: {local_start.isoformat()}\n"
            f"Fin: {local_end.isoformat()}\n"
            f"Zona horaria: {proposal.timezone_name}"
        ),
        status="pending",
    )
    session.add(event)
    session.flush()
    return {"estado": "confirmada", "cita_id": appointment.id, "notificacion_id": event.id}
