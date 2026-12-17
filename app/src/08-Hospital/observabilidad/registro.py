"""Registro acotado: guarda metadatos HTTP, nunca cuerpos, tokens ni identificadores clínicos."""
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path

RUTA = os.environ.get("OBS_DB", "/observacion/peticiones.db")
MAX_FILAS = 2000
RUTAS = (
    (r"/v1/pacientes/[^/]+/historia", "/v1/pacientes/{id}/historia"),
    (r"/v1/ingresos/[^/]+/alta", "/v1/ingresos/{id}/alta"),
    (r"/v1/polizas/[^/]+/cobertura", "/v1/polizas/{id}/cobertura"),
)
FIJAS = {"/salud/vivo", "/salud/listo", "/info", "/metricas",
         "/v1/camas", "/v1/pacientes", "/v1/ingresos", "/v1/eventos",
         "/v1/auditoria", "/v1/notificaciones", "/v1/tokens"}


def ruta_segura(ruta):
    ruta = ruta.split("?", 1)[0]
    if ruta in FIJAS:
        return ruta
    for patron, plantilla in RUTAS:
        if re.fullmatch(patron, ruta):
            return plantilla
    return "/ruta-no-catalogada"


def conectar():
    Path(RUTA).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(RUTA, timeout=1)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA journal_size_limit=1048576")
    c.execute("PRAGMA max_page_count=4096")
    c.execute("""CREATE TABLE IF NOT EXISTS peticiones (
      sec INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT, traza TEXT,
      ts REAL, replica TEXT, origen TEXT, destino TEXT, metodo TEXT,
      ruta TEXT, codigo INTEGER, ms REAL, bytes_entrada INTEGER,
      bytes_salida INTEGER, completa INTEGER)""")
    return c


def guardar(*, traza, replica, origen, destino, metodo, ruta, codigo, ms,
            bytes_entrada=None, bytes_salida=None, completa=True):
    with conectar() as c:
        c.execute("""INSERT INTO peticiones
          (id,traza,ts,replica,origen,destino,metodo,ruta,codigo,ms,
           bytes_entrada,bytes_salida,completa) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (uuid.uuid4().hex, traza, time.time(), replica, origen, destino,
           metodo if metodo in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "OTRO",
           ruta_segura(ruta), codigo, round(ms, 2), bytes_entrada, bytes_salida, int(completa)))
        c.execute("DELETE FROM peticiones WHERE sec <= (SELECT MAX(sec)-? FROM peticiones)", (MAX_FILAS,))
    c.close()


def ultimas(limite=200):
    with conectar() as c:
        filas = [dict(f) for f in c.execute(
            "SELECT * FROM peticiones ORDER BY sec DESC LIMIT ?", (min(limite, MAX_FILAS),))]
    c.close()
    return filas
