"""GET /v1/auditoria counters and the S12 analytics. OWNER: Gonzalo.

You will need app.comun.eventos.pendientes() and app.comun.db.lectura().
"""


def auditoria(c) -> dict:
    """Called by app/main.py with a read connection. Minimum fields from our fiche:
    completados, rechazados, importe_completado_cent, pendientes.

    TODO (Gonzalo):
      - pendientes = estado IN ('pendiente','cargado').
      - Also useful for the integrity check: how many completed payments lack a cargo or an
        abono in pagos_movimientos (it must be 0), and eventos_pendientes.
    """
    return {"completados": 0, "rechazados": 0, "importe_completado_cent": 0, "pendientes": 0,
            "sin_implementar": True}


def analitica() -> dict:
    """S12: per day, count and amount by estado, and p50/p99 time from created to final.

    TODO (Gonzalo): one SQL GROUP BY date(creado, 'unixepoch'), estado.
    """
    return {"dias": [], "sin_implementar": True}
