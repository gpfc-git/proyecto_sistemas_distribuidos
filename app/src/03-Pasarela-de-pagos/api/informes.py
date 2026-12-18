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


ESTADOS = ("pendiente", "cargado", "completado", "rechazado", "reembolsado")


def _euros(centimos: int) -> str:
    """1234567 -> '12.345,67 €' (formato español)."""
    return f"{centimos / 100:,.2f} €".replace(",", "_").replace(".", ",").replace("_", ".")


def panel() -> str:
    """GET /v1/panel: página pública para el QR de la defensa. Lee la base compartida, así que las dos
    réplicas enseñan lo mismo (el /metricas de la plantilla cuenta por réplica). Solo recuentos, importes
    y estados: ni ids, ni IBAN, ni concepto. Ningún texto viene del usuario, así que no hay nada que escapar."""
    with lectura() as conexion:
        conexion.execute("BEGIN")   # una sola foto para las dos consultas (WAL)
        filas_estado = conexion.execute(
            "SELECT estado, COUNT(*) AS pagos, COALESCE(SUM(importe_cent), 0) AS importe_cent FROM pagos GROUP BY estado"
        ).fetchall()
        ultimos = conexion.execute(
            """SELECT estado, importe_cent, CAST(unixepoch('subsec') - actualizado AS INTEGER) AS hace   -- segundos; el contenedor va en UTC
               FROM pagos ORDER BY actualizado DESC LIMIT 8""").fetchall()
    por_estado = {fila["estado"]: fila for fila in filas_estado}
    tarjetas = "".join(
        f'<div class="tarjeta {estado}"><span>{estado}</span><b>{por_estado[estado]["pagos"] if estado in por_estado else 0}</b>'
        f'<small>{_euros(por_estado[estado]["importe_cent"] if estado in por_estado else 0)}</small></div>'
        for estado in ESTADOS)
    lista = "".join(
        f'<li><time>hace {fila["hace"]} s</time><span class="{fila["estado"]}">{fila["estado"]}</span>'
        f'<b>{_euros(fila["importe_cent"])}</b></li>' for fila in ultimos) or "<li>Todavía no hay pagos</li>"
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="2"><title>Pasarela de pagos · en directo</title>
<style>
  body {{ margin: 0; padding: 20px; background: #0d0b1f; color: #e8e6f5; font-family: system-ui, sans-serif; }}
  h1 {{ margin: 0; font-size: 1.4rem; }} h1 i {{ color: #ff3b6b; font-style: normal; }}
  p {{ margin: 4px 0 20px; color: #8f8ab0; font-size: .85rem; }}
  .tarjetas {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; }}
  .tarjeta {{ border: 1px solid currentColor; border-radius: 10px; padding: 12px; box-shadow: 0 0 12px -4px currentColor; }}
  .tarjeta span {{ font-size: .8rem; text-transform: uppercase; letter-spacing: .08em; }}
  .tarjeta b {{ display: block; font-size: 2rem; color: #fff; font-variant-numeric: tabular-nums; }}
  .tarjeta small {{ color: #b9b4d6; font-variant-numeric: tabular-nums; }}
  .pendiente, .cargado {{ color: #ffb020; }} .completado {{ color: #2ee6a6; }}
  .rechazado {{ color: #ff3b6b; }} .reembolsado {{ color: #3bc9ff; }}
  h2 {{ font-size: 1rem; margin: 28px 0 8px; }}
  ul {{ list-style: none; margin: 0; padding: 0; }}
  li {{ display: flex; gap: 12px; padding: 8px 0; border-bottom: 1px solid #262245; font-variant-numeric: tabular-nums; }}
  li time {{ color: #8f8ab0; }} li b {{ margin-left: auto; font-weight: 500; }}
</style></head><body>
<h1><i>●</i> Pasarela de pagos en directo</h1>
<p>Equipo E03 · se actualiza cada 2 s · los pagos los piden Hacienda y la Aseguradora</p>
<div class="tarjetas">{tarjetas}</div>
<h2>Últimos cambios</h2><ul>{lista}</ul>
</body></html>"""
