"""Analítica de recaudación por lotes (S12). (Lucas)

La recaudación no se suma en cada petición. Un lote la recalcula entera, como mucho cada
ANALITICA_CADA segundos, y la deja en la tabla recaudacion_diaria; el endpoint solo lee esa tabla.
Así un inspector que refresca el panel en pleno «último día del plazo» no recorre todas las
declaraciones mientras la cola está trabajando.

Recaudado = SUM(importe_cent) de las declaraciones con cobro_estado='completado',
agrupado por el día en que se cobraron (columna cobrado). Ver INTERFAZ.md.
"""
import os
import time

from fastapi import APIRouter, Depends

from app.comun import auth, db

CADA = float(os.environ.get("ANALITICA_CADA", "60"))      # segundos entre lotes

ESQUEMA = """
CREATE TABLE IF NOT EXISTS recaudacion_diaria (
  dia            TEXT PRIMARY KEY,                       -- AAAA-MM-DD (UTC)
  recaudado_cent INTEGER NOT NULL,
  cobros         INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS analitica_lotes (
  nombre    TEXT PRIMARY KEY,
  calculado REAL NOT NULL                                -- cuándo terminó el último lote
);
"""

router = APIRouter()


def recalcular(c, ahora=None):
    """El lote: rehace la tabla entera a partir de los cobros completados.
    Va dentro de una transacción: quien lee ve el lote anterior o el nuevo, nunca uno a medias."""
    ahora = time.time() if ahora is None else ahora
    c.execute("DELETE FROM recaudacion_diaria")
    c.execute("""
        INSERT INTO recaudacion_diaria (dia, recaudado_cent, cobros)
        SELECT date(cobrado, 'unixepoch'), SUM(importe_cent), COUNT(*)
        FROM declaraciones
        WHERE cobro_estado = 'completado' AND cobrado IS NOT NULL
        GROUP BY date(cobrado, 'unixepoch')""")
    c.execute("INSERT OR REPLACE INTO analitica_lotes (nombre, calculado) VALUES ('recaudacion', ?)", (ahora,))
    return ahora


def _ultimo_lote(c):
    fila = c.execute("SELECT calculado FROM analitica_lotes WHERE nombre = 'recaudacion'").fetchone()
    return fila[0] if fila else None


def _reciente(calculado):
    return calculado is not None and time.time() - calculado < CADA


def asegurar_lote():
    """Recalcula solo si el último lote tiene más de CADA segundos.
    Se vuelve a mirar dentro de BEGIN IMMEDIATE: si dos réplicas llegan a la vez, la segunda
    encuentra el lote recién hecho por la primera y no repite el trabajo."""
    with db.lectura() as c:
        calculado = _ultimo_lote(c)
    if _reciente(calculado):
        return calculado
    with db.transaccion() as c:
        calculado = _ultimo_lote(c)
        if _reciente(calculado):
            return calculado
        return recalcular(c)


@router.get("/analitica/recaudacion")
def recaudacion(usuario: dict = Depends(auth.con_rol("inspector"))):
    calculado = asegurar_lote()
    with db.lectura() as c:
        dias = [dict(f) for f in c.execute(
            "SELECT dia, recaudado_cent, cobros FROM recaudacion_diaria ORDER BY dia")]
    return {"dias": dias,
            "total_cent": sum(d["recaudado_cent"] for d in dias),
            "calculado": calculado,          # los datos pueden tener hasta cada_s segundos de retraso
            "cada_s": CADA}
