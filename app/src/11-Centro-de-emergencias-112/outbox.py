"""Entrega de eventos P08 con la política de destinos aplicada en cada intento."""

import json
import logging
import time
from threading import Event

from app import config
from app.comun import db

from . import transporte

log = logging.getLogger("eventos")


def _destino_habilitado(destino: str) -> bool:
    base = config.url_de(destino)
    if not transporte.destino_autorizado(destino, base):
        return False
    return destino != "hospital" or (
        transporte.avisos_hospital_habilitados() and base.startswith("https://")
    )


def enviar_pendientes() -> None:
    if not transporte.identidad_protegida():
        return
    destinos = tuple(destino for destino in transporte.DESTINOS_CIUDAD if _destino_habilitado(destino))
    if not destinos:
        return

    # Filtrar antes del lote deja avanzar un destino activo aunque haya avisos anteriores desactivados.
    parametros = ", ".join("?" for _ in destinos)
    with db.lectura() as c:
        filas = c.execute(
            f"""SELECT * FROM outbox WHERE enviado=0 AND proximo<=? AND destino IN ({parametros})
                ORDER BY rowid LIMIT 20""",
            (time.time(), *destinos),
        ).fetchall()
    for fila in filas:
        try:
            respuesta = transporte.llamar(fila["destino"], "POST", "/v1/eventos",
                                          json=json.loads(fila["cuerpo"]), clave=fila["id"])
            enviado = 200 <= respuesta.status_code < 300
        except Exception:
            # Un fallo de transporte o de emisión del token deja el evento pendiente.
            enviado = False
        with db.transaccion() as c:
            if enviado:
                c.execute("UPDATE outbox SET enviado=1 WHERE id=?", (fila["id"],))
            else:
                espera = 2 ** min(6, fila["intentos"])
                c.execute(
                    "UPDATE outbox SET intentos=intentos+1, proximo=? WHERE id=? AND enviado=0 AND intentos=?",
                    (time.time() + min(60, espera), fila["id"], fila["intentos"]),
                )


def ejecutar(parar: Event) -> None:
    while not parar.is_set():
        try:
            enviar_pendientes()
        except Exception as error:
            log.warning("outbox P08: %s", type(error).__name__)
        parar.wait(1)
