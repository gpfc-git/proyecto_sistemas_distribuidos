"""Contadores de GET /v1/auditoria y la analítica de S12. RESPONSABLE: Gonzalo."""
from app.comun import eventos
from app.comun.db import lectura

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
                  -- Por paso y no por estado: un reembolso a medias sigue 'completado' (D14).
                  COUNT(*) FILTER (WHERE paso != 'fin')                      AS pendientes,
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
    """S12: por día (UTC, el de creación), número e importe por estado, y segundos desde creado hasta el estado
    final (media y máximo). Solo cuentan completado y rechazado: un reembolso reescribe `actualizado` más tarde,
    también uno fallido, que deja el pago en completado con motivo (DESIGN.md, D13)."""
    with lectura() as c:
        c.execute("BEGIN")   # una sola foto para las dos consultas (WAL)
        por_estado = c.execute(
            """SELECT date(creado, 'unixepoch') AS dia, estado, COUNT(*) AS pagos, SUM(importe_cent) AS importe_cent
               FROM pagos GROUP BY dia, estado ORDER BY dia DESC, estado""").fetchall()
        tiempos = c.execute(
            """SELECT date(creado, 'unixepoch') AS dia, AVG(actualizado - creado) AS media, MAX(actualizado - creado) AS max
               FROM pagos WHERE paso = 'fin' AND estado IN ('completado', 'rechazado')
                 AND (estado = 'rechazado' OR motivo IS NULL)
               GROUP BY dia""").fetchall()
    dias = {}
    for f in por_estado:
        dia = dias.setdefault(f["dia"], {"dia": f["dia"], "por_estado": {}, "segundos_hasta_final": None})
        dia["por_estado"][f["estado"]] = {"pagos": f["pagos"], "importe_cent": f["importe_cent"]}
    for f in tiempos:
        dias[f["dia"]]["segundos_hasta_final"] = {"media": round(f["media"], 3), "max": round(f["max"], 3)}
    return {"dias": list(dias.values())}
