"""Dominio del Hospital (E08 / P06). Solo une las piezas."""
from fastapi import APIRouter

from app.comun import eventos

from . import ingresos, pacientes

DEPENDENCIAS = ["aseguradora", "identidad", "notificaciones"]

ESQUEMA = pacientes.ESQUEMA + ingresos.ESQUEMA

router = APIRouter()
for _m in (pacientes, ingresos):
    router.include_router(_m.router)


def auditoria(c) -> dict:
    return {**pacientes.auditoria(c), **ingresos.auditoria(c), "eventos_pendientes": eventos.pendientes()}


def al_recibir_evento(c, evento: dict) -> None:
    """Se llama una vez por id de evento, dentro de una transacción."""
    pacientes.al_recibir_evento(c, evento)
