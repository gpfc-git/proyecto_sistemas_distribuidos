"""Ingresos, altas y camas. (Andrea)."""
from fastapi import APIRouter

router = APIRouter(prefix="/v1")

ESQUEMA = ""


def de_paciente(c, paciente_id: str) -> list[dict]:
    """Ingresos de un paciente. La usa pacientes.py para la historia."""
    raise NotImplementedError("de_paciente() pendiente en ingresos.py")


def auditoria(c) -> dict:
    return {}  # pendiente: camas_totales, camas_ocupadas, ingresos, altas
