"""Pagos FALSO para la prueba de caos de Hacienda (equipo 07). Solo lo que usa Hacienda:
POST /v1/pagos con Idempotency-Key y GET /v1/pagos/{id}. Guarda los pagos en un fichero SQLite
para que, si se tira y se vuelve a levantar, recuerde las claves y no cobre dos veces.
Uso: python app/src/07-Agencia-tributaria/pagos_falso.py   (puerto 9001)"""
import contextlib
import os
import sqlite3
import uuid

import uvicorn
from fastapi import FastAPI, Header, HTTPException

RUTA = os.environ.get("PAGOS_DB", "pagos_falso.db")
app = FastAPI(title="pagos falso (solo desarrollo)")


def conectar():
    c = sqlite3.connect(RUTA, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS pagos (clave TEXT PRIMARY KEY, id TEXT, importe_cent INTEGER,"
              " llamadas INTEGER DEFAULT 1)")
    return c


@app.post("/v1/pagos", status_code=201)
def pagar(pago: dict, idempotency_key: str = Header()):
    with contextlib.closing(conectar()) as c:
        c.execute("INSERT INTO pagos (clave, id, importe_cent) VALUES (?,?,?)"
                  " ON CONFLICT(clave) DO UPDATE SET llamadas=llamadas+1",
                  (idempotency_key, uuid.uuid4().hex, pago["importe_cent"]))
        fila = c.execute("SELECT id FROM pagos WHERE clave=?", (idempotency_key,)).fetchone()
    return {"id": fila["id"], "estado": "completado"}


@app.get("/v1/pagos/{id_pago}")
def consultar(id_pago: str):
    with contextlib.closing(conectar()) as c:
        fila = c.execute("SELECT id FROM pagos WHERE id=?", (id_pago,)).fetchone()
    if not fila:
        raise HTTPException(404, {"error": "no_existe", "detalle": id_pago})
    return {"id": fila["id"], "estado": "completado"}


# para comprobar al final de la prueba que nadie ha pagado dos veces
@app.get("/resumen")
def resumen():
    with contextlib.closing(conectar()) as c:
        pagos, llamadas = c.execute("SELECT COUNT(*), COALESCE(SUM(llamadas), 0) FROM pagos").fetchone()
    return {"pagos": pagos, "llamadas": llamadas}


@app.get("/salud/listo")
def listo():
    return {"estado": "listo"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9001)
