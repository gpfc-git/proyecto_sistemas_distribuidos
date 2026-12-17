"""Arranque de P04 con un emisor por cola en el volumen común de las réplicas Linux."""
import json
import logging
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from app import config
from app.comun import cliente, db

log = logging.getLogger("banco.envios")
LOTE = 20


@contextmanager
def turno(cola):
    import fcntl

    path = Path(config.DB_RUTA).with_suffix(f".{cola}.lock")
    with path.open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def pendientes(cola):
    consulta = {
        "outbox": """SELECT id AS clave, destino, cuerpo, intentos FROM outbox
                     WHERE enviado = 0 AND proximo <= ? ORDER BY rowid LIMIT ?""",
        "avisos": """SELECT clave, 'notificaciones' AS destino, cuerpo, intentos FROM avisos
                     WHERE estado = 'pendiente' AND proximo <= ? ORDER BY rowid LIMIT ?""",
    }[cola]
    with db.lectura() as c:
        return c.execute(consulta, (time.time(), LOTE)).fetchall()


def enviar_lote(cola):
    ruta = {"outbox": "/v1/eventos", "avisos": "/v1/notificaciones"}[cola]
    resultados = []
    bloqueados = set()
    for fila in pendientes(cola):
        destino = fila["destino"]
        if destino in bloqueados:
            continue
        try:
            respuesta = cliente.llamar(destino, "POST", ruta, json=json.loads(fila["cuerpo"]),
                                       clave=fila["clave"], intentos=1)
            codigo = respuesta.status_code
        except cliente.CircuitoAbierto:
            bloqueados.add(destino)
            continue
        except Exception:
            codigo = None
        exito = codigo is not None and 200 <= codigo < 300
        descartar = cola == "avisos" and codigo is not None and 400 <= codigo < 500 and codigo != 429
        if not (exito or descartar):
            bloqueados.add(destino)
        intentos = fila["intentos"]
        proximo = time.time() + min(60, 2 ** min(6, intentos))
        if cola == "outbox":
            resultados.append((int(exito), intentos + int(not exito), proximo, fila["clave"], intentos))
        else:
            estado = "enviado" if exito else "descartado" if descartar else "pendiente"
            resultados.append((estado, intentos + int(not exito), proximo, fila["clave"], intentos))
    if not resultados:
        return
    actualizar = {
        "outbox": """UPDATE outbox SET enviado=?, intentos=?, proximo=?
                     WHERE id=? AND enviado=0 AND intentos=?""",
        "avisos": """UPDATE avisos SET estado=?, intentos=?, proximo=?
                     WHERE clave=? AND estado='pendiente' AND intentos=?""",
    }[cola]
    with db.transaccion() as c:
        c.executemany(actualizar, resultados)


def despachar(cola, fin):
    while not fin.is_set():
        try:
            with turno(cola) as disponible:
                if disponible:
                    enviar_lote(cola)
        except Exception:
            log.exception("No se pudo procesar la cola %s", cola)
        fin.wait(1)


@asynccontextmanager
async def ciclo(app):
    from app import dominio

    db.crear_esquema(dominio.ESQUEMA)
    dominio.arrancar_alertas()
    fin = threading.Event()
    hilos = [threading.Thread(target=despachar, args=(cola, fin), name=cola, daemon=True)
             for cola in ("outbox", "avisos")]
    for hilo in hilos:
        hilo.start()
    try:
        yield
    finally:
        fin.set()
        for hilo in hilos:
            hilo.join(timeout=2)


def crear_app():
    from app.main import app

    app.router.lifespan_context = ciclo
    return app
