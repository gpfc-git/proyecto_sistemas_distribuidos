"""Entrada opcional de Hospital: observa HTTP sin cambiar los archivos comunes."""
import asyncio
import contextvars
import logging
import os
import socket
import time
import uuid

from app.main import app as hospital
from app.comun import cliente
from . import registro

REPLICA = os.environ.get("OBS_REPLICA", socket.gethostname())
traza_actual = contextvars.ContextVar("obs_traza", default=None)
log = logging.getLogger("hospital.observacion")


def anotar(**datos):
    try:
        registro.guardar(replica=REPLICA, **datos)
    except (OSError, registro.sqlite3.Error):
        # El fallo del registro no debe impedir un ingreso.
        log.error("No se pudo guardar una observacion HTTP; revisar volumen de observacion")


llamar_original = cliente.llamar


def llamar_observado(servicio, metodo, ruta, *args, **kwargs):
    inicio = time.perf_counter()
    codigo, salida = 0, None
    try:
        respuesta = llamar_original(servicio, metodo, ruta, *args, **kwargs)
        codigo = respuesta.status_code
        if respuesta.is_stream_consumed:
            salida = len(respuesta.content)
        return respuesta
    finally:
        destino = servicio if servicio in {"aseguradora", "notificaciones", "identidad"} else "otro-servicio"
        anotar(traza=traza_actual.get(), origen="hospital", destino=destino,
               metodo=metodo, ruta=ruta, codigo=codigo,
               ms=(time.perf_counter()-inicio)*1000, bytes_salida=salida,
               completa=codigo != 0)


class Observador:
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            global llamar_original
            llamar_original = cliente.llamar
            registro_http = logging.getLogger("http")
            desactivado = registro_http.disabled
            cliente.llamar = llamar_observado
            registro_http.disabled = True
            try:
                return await hospital(scope, receive, send)
            finally:
                cliente.llamar = llamar_original
                registro_http.disabled = desactivado
        if scope["type"] != "http":
            return await hospital(scope, receive, send)
        traza = uuid.uuid4().hex
        token = traza_actual.set(traza)
        # Una traza nueva evita registrar texto arbitrario enviado en X-Request-Id.
        scope = dict(scope)
        scope["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() != b"x-request-id"]
        scope["headers"].append((b"x-request-id", traza.encode()))
        inicio = time.perf_counter()
        codigo, entrada, salida, completa = 500, 0, 0, False

        async def recibir():
            nonlocal entrada
            mensaje = await receive()
            if mensaje["type"] == "http.request":
                entrada += len(mensaje.get("body", b""))
            return mensaje

        async def enviar(mensaje):
            nonlocal codigo, salida, completa
            if mensaje["type"] == "http.response.start":
                codigo = mensaje["status"]
            if mensaje["type"] == "http.response.body":
                salida += len(mensaje.get("body", b""))
                completa = not mensaje.get("more_body", False)
            await send(mensaje)

        try:
            await hospital(scope, recibir, enviar)
        finally:
            # Las sondas no llenan la lista de operaciones del hospital.
            if scope["path"] not in {"/salud/vivo", "/salud/listo", "/metricas", "/info"}:
                await asyncio.to_thread(
                    anotar, traza=traza, origen="clientes", destino="hospital",
                    metodo=scope["method"], ruta=scope["path"], codigo=codigo,
                    ms=(time.perf_counter()-inicio)*1000, bytes_entrada=entrada,
                    bytes_salida=salida, completa=completa)
            traza_actual.reset(token)


app = Observador()
