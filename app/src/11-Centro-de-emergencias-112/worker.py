"""Procesa una reserva por vez mediante la cola persistente del 112."""

import logging
from collections.abc import Callable
from threading import Event
from time import monotonic

from . import cola, integraciones

log = logging.getLogger(__name__)
CADENCIA_S = 0.25


def procesar_siguiente(
    asignar: Callable[[cola.Reserva], integraciones.ResultadoAsignacion] = integraciones.asignar,
) -> bool:
    """Devuelve si tomó trabajo. El callback de Hospital corre sin transacción."""
    reserva = cola.reservar(duracion_s=6)
    if reserva is None:
        return False

    inicio = monotonic()
    confirmada = None
    try:
        resultado = asignar(reserva)
        motivo = resultado.motivo
        if resultado.estado == "asignado":
            motivo = "confirmacion_incompleta"
            if resultado.referencia_asignacion:
                confirmada = cola.confirmar_asignacion(
                    reserva, persistir_local=integraciones.persistir_aviso_asignacion,
                )
                motivo = "asignado" if confirmada else "reserva_obsoleta"
    except Exception as error:
        if cola.es_contencion(error):
            motivo = "confirmacion_sqlite_ocupado"
        else:
            log.error("intento_fallido", extra={"extra_json": {
                "incidente_id": reserva.incidente_id, "tipo_error": type(error).__name__,
            }})
            motivo = "error_inesperado"

    if confirmada is None:
        try:
            if not _reprogramar(reserva):
                motivo = "reserva_obsoleta"
        except Exception as error:
            if not cola.es_contencion(error):
                raise
            # La reserva sigue siendo recuperable al vencer.
            motivo = "reintento_sqlite_ocupado"

    log.info("intento_asignacion", extra={"extra_json": {
        "incidente_id": reserva.incidente_id, "gravedad": reserva.gravedad,
        "intento": reserva.intento, "resultado": motivo,
        "duracion_ms": round((monotonic() - inicio) * 1000, 1),
    }})
    return True


def _reprogramar(reserva: cola.Reserva) -> bool:
    demora = min(60, 2 ** min(reserva.intento - 1, 6))
    return cola.reprogramar(reserva, demora_s=demora)


def ejecutar(parar: Event) -> None:
    while not parar.is_set():
        try:
            if not procesar_siguiente():
                parar.wait(CADENCIA_S)
        except Exception as error:
            if cola.es_contencion(error):
                log.info("worker_sqlite_ocupado")
                parar.wait(CADENCIA_S)
            else:
                log.error("worker_fallo", extra={"extra_json": {"tipo_error": type(error).__name__}})
                parar.wait(1)
