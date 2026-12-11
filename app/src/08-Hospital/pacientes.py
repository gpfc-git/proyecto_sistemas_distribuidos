"""Pacientes e historia clínica. (Kevin)."""
from fastapi import APIRouter

router = APIRouter(prefix="/v1")

ESQUEMA = ""


def obtener(c, paciente_id: str) -> dict | None:
    """El paciente, o None si no existe. La usa ingresos.py."""
    raise NotImplementedError("obtener() pendiente en pacientes.py")


def auditoria(c) -> dict:
    return {}


def al_recibir_evento(c, evento: dict) -> None:
    """Falla a propósito hasta que exista: así quien lo envía reintenta y el evento no se pierde."""
    if evento["tipo"] == "incidente.asignado":
        raise NotImplementedError("incidente.asignado pendiente en pacientes.py")
