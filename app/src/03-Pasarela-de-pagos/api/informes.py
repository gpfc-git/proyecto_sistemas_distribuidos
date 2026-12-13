"""Contadores de GET /v1/auditoria y la analítica de S12. RESPONSABLE: Gonzalo."""
from app.comun import eventos

# Fallos seguidos en el paso actual para contar un pago como atascado (DESIGN.md, D14).
ATASCADO_INTENTOS = 10


def auditoria(c) -> dict:
    """La llama app/main.py con una conexión de lectura. Los campos de la ficha, más los que comprueban
    las reglas de integridad del profesor: completados_sin_cargo_o_abono y
    rechazados_con_cargo_sin_compensar deben ser 0."""
    f = c.execute(
        """SELECT COUNT(*) FILTER (WHERE estado = 'completado')              AS completados,
                  COUNT(*) FILTER (WHERE estado = 'rechazado')               AS rechazados,
                  COUNT(*) FILTER (WHERE estado = 'reembolsado')             AS reembolsados,
                  COALESCE(SUM(importe_cent) FILTER (WHERE estado = 'completado'), 0)
                                                                             AS importe_completado_cent,
                  COUNT(*) FILTER (WHERE estado IN ('pendiente', 'cargado')) AS pendientes,
                  COUNT(*) FILTER (WHERE paso != 'fin' AND intentos >= ?)    AS atascados,
                  -- Regla 1: todo completado tiene un cargo y un abono del mismo importe.
                  COUNT(*) FILTER (WHERE estado = 'completado' AND (
                      NOT EXISTS (SELECT 1 FROM pagos_movimientos m WHERE m.pago_id = p.id
                                  AND m.paso = 'cargo' AND m.importe_cent = p.importe_cent)
                   OR NOT EXISTS (SELECT 1 FROM pagos_movimientos m WHERE m.pago_id = p.id
                                  AND m.paso = 'abono' AND m.importe_cent = p.importe_cent)))
                                                                             AS completados_sin_cargo_o_abono,
                  -- Regla 2: un rechazado no deja cargos sin compensar.
                  COUNT(*) FILTER (WHERE estado = 'rechazado'
                      AND EXISTS (SELECT 1 FROM pagos_movimientos m WHERE m.pago_id = p.id AND m.paso = 'cargo')
                      AND NOT EXISTS (SELECT 1 FROM pagos_movimientos m WHERE m.pago_id = p.id AND m.paso = 'compensa'))
                                                                             AS rechazados_con_cargo_sin_compensar
           FROM pagos p""", (ATASCADO_INTENTOS,)).fetchone()
    return dict(f) | {"eventos_pendientes": eventos.pendientes()}


def analitica() -> dict:
    """S12: por día, número e importe por estado, y tiempo p50/p99 desde creado hasta final.

    TODO (Gonzalo): un SQL GROUP BY date(creado, 'unixepoch'), estado.
    """
    return {"dias": [], "sin_implementar": True}
