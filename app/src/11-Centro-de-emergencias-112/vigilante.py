"""Escala críticos cerca de su vencimiento, independientemente de Hospital."""

import logging
from threading import Event
from time import monotonic

from . import cola

log = logging.getLogger(__name__)
LOTE = 100
CADENCIA_S = 0.1


def revisar_criticos() -> list[str]:
    inicio = monotonic()
    # Tras reprogramar, ya hubo un intento sin asignación. Si sigue pendiente,
    # registramos la marca local desde los 2 s de edad; los demás esperan 3 s.
    escalados = cola.escalar_criticos(anticipacion_s=2, anticipacion_reintento_s=3, limite=LOTE)
    duracion_ms = round((monotonic() - inicio) * 1000, 1)
    for incidente_id in escalados:
        log.warning("critico_escalado", extra={"extra_json": {
            "incidente_id": incidente_id, "gravedad": 5, "duracion_lote_ms": duracion_ms,
        }})
    return escalados


def ejecutar(parar: Event) -> None:
    while not parar.is_set():
        try:
            if len(revisar_criticos()) < LOTE:
                parar.wait(CADENCIA_S)
        except Exception as error:
            if cola.es_contencion(error):
                log.info("vigilante_sqlite_ocupado")
            else:
                log.error("vigilante_fallo", extra={"extra_json": {"tipo_error": type(error).__name__}})
            parar.wait(CADENCIA_S)
