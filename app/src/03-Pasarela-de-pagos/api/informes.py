"""Contadores de GET /v1/auditoria y la analítica de S12. RESPONSABLE: Gonzalo.

Necesitarás app.comun.eventos.pendientes() y app.comun.db.lectura().
"""


def auditoria(c) -> dict:
    """La llama app/main.py con una conexión de lectura. Campos mínimos de nuestra ficha:
    completados, rechazados, importe_completado_cent, pendientes.

    TODO (Gonzalo):
      - pendientes = estado IN ('pendiente','cargado').
      - Útil también para la comprobación de integridad: cuántos pagos completados no tienen
        cargo o abono en pagos_movimientos (debe ser 0), y eventos_pendientes.
    """
    return {"completados": 0, "rechazados": 0, "importe_completado_cent": 0, "pendientes": 0,
            "sin_implementar": True}


def analitica() -> dict:
    """S12: por día, número e importe por estado, y tiempo p50/p99 desde creado hasta final.

    TODO (Gonzalo): un SQL GROUP BY date(creado, 'unixepoch'), estado.
    """
    return {"dias": [], "sin_implementar": True}
