"""Entrega de eventos P08 con la política de destinos aplicada en cada intento."""

import json
import logging
import time
from threading import Event

from app import config
from app.comun import cliente, db

from .transporte import destino_autorizado, identidad_protegida

log = logging.getLogger("eventos")


def enviar_pendientes() -> None:
    with db.lectura() as c:
        filas = c.execute(
            "SELECT * FROM outbox WHERE enviado=0 AND proximo<=? ORDER BY rowid LIMIT 20",
            (time.time(),),
        ).fetchall()
    for fila in filas:
        destino = fila["destino"]
        enviado = False
        if identidad_protegida() and destino_autorizado(destino, config.url_de(destino)):
            try:
                # El cliente común verifica TLS y HTTPX no sigue redirecciones.
                respuesta = cliente.llamar(destino, "POST", "/v1/eventos",
                                           json=json.loads(fila["cuerpo"]), clave=fila["id"], intentos=1)
                enviado = 200 <= respuesta.status_code < 300
            except Exception:
                # Un fallo de transporte o de emisión del token deja el evento pendiente.
                pass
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
