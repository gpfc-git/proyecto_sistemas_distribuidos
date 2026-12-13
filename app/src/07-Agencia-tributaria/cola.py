import contextlib
import logging
import os
import threading
import time

from app.comun import db, eventos
from . import alerta, calculo, cobro, movimientos

log = logging.getLogger("cola")

# en los tests se apaga y se llama a procesar() a mano
COLA_ACTIVA = os.environ.get("COLA_ACTIVA", "1") == "1"
LOTE = 50


def calcular_pendientes():
    # BEGIN IMMEDIATE deja escribir a una sola réplica a la vez, así que dos réplicas
    # nunca calculan la misma declaración
    with db.transaccion() as c:
        pendientes = c.execute("SELECT * FROM declaraciones WHERE estado='recibida' ORDER BY creado LIMIT ?",
                               (LOTE,)).fetchall()
        for declaracion in pendientes:
            retenido = movimientos.retenciones(c, declaracion["contribuyente"], declaracion["ejercicio"])
            liquidacion = calculo.liquidar(declaracion["ingresos_cent"], retenido)
            cobro_estado = "pendiente" if liquidacion["resultado"] == "a_pagar" else None
            c.execute("UPDATE declaraciones SET estado='resuelta', resultado=?, cuota_cent=?, retenciones_cent=?,"
                      " importe_cent=?, cobro_estado=? WHERE id=?",
                      (liquidacion["resultado"], liquidacion["cuota_cent"], liquidacion["retenciones_cent"],
                       liquidacion["importe_cent"], cobro_estado, declaracion["id"]))
            # outbox: el evento se guarda en la misma transacción, o se guardan los dos o ninguno
            eventos.publicar(c, "notificaciones", "declaracion.resuelta", {
                "declaracion": declaracion["id"], "destinatario": declaracion["contribuyente"],
                "contribuyente": declaracion["contribuyente"], "ejercicio": declaracion["ejercicio"],
                "resultado": liquidacion["resultado"], "importe_cent": liquidacion["importe_cent"]})
    return len(pendientes)


def procesar():
    return calcular_pendientes(), cobro.cobrar_pendientes()


def bucle(tarea):
    while True:
        # si un error matara el hilo, la cola dejaría de vaciarse sin que nadie se enterase
        try:
            tarea()
        except Exception as e:
            log.warning("error en %s: %s", tarea.__name__, e)
        time.sleep(0.5)


# fastapi lo ejecuta después del arranque de main.py, que es quien crea las tablas
@contextlib.asynccontextmanager
async def ciclo_de_vida(app):
    if COLA_ACTIVA:
        # un hilo para calcular y otro para cobrar: si pagos va lento, las declaraciones se siguen calculando
        threading.Thread(target=bucle, args=(calcular_pendientes,), daemon=True).start()
        threading.Thread(target=bucle, args=(cobro.cobrar_pendientes,), daemon=True).start()
        threading.Thread(target=bucle, args=(alerta.revisar,), daemon=True).start()
    yield
