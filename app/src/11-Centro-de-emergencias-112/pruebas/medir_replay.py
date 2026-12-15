"""Mide replay y alta nueva mientras una conexión retiene el escritor SQLite."""

import argparse
import json
import logging
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from time import monotonic, sleep
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from demo_profesor import CARPETA, alta, bloquear_red, preparar_cabeceras


def medir(ruta: Path, retencion: float) -> dict:
    os.environ.update(
        DB_RUTA=str(ruta), DOMINIO_CARPETA=CARPETA.name, SERVICIO="emergencias", PAREJA="P08",
        CIUDAD_JSON="", IDENTIDAD_URL="https://identidad.invalid", URL_HOSPITAL="", URL_NOTIFICACIONES="",
    )
    from app import config, dominio  # Registra el paquete equipo.
    from equipo import autenticacion, web

    credenciales = preparar_cabeceras(autenticacion)
    salida = {}
    with patch.dict(config.CIUDAD, {"identidad": "https://identidad.invalid"}), \
            patch.object(httpx.HTTPTransport, "handle_request", bloquear_red), \
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", bloquear_red), \
            TestClient(web.app) as cliente, ThreadPoolExecutor(2) as peticiones, \
            closing(sqlite3.connect(ruta, isolation_level=None)) as escritora:
        ciudadano = credenciales["ciudadano"]
        confirmada = alta(cliente, ciudadano, "confirmada", 5)
        assert confirmada.status_code == 201
        inicio_comun = Barrier(3, timeout=5)

        def enviar(clave):
            inicio_comun.wait()
            inicio = monotonic()
            respuesta = alta(cliente, ciudadano, clave, 5)
            fin = monotonic()
            assert respuesta.status_code == 201
            return respuesta, inicio, fin

        escritora.execute("BEGIN IMMEDIATE")
        inicio_bloqueo = monotonic()
        try:
            replay = peticiones.submit(enviar, "confirmada")
            nueva = peticiones.submit(enviar, "nueva")
            inicio_comun.wait()
            sleep(retencion)
        finally:
            fin_retencion = monotonic()
            escritora.execute("COMMIT")

        for nombre, futuro in (("replay", replay), ("alta_nueva", nueva)):
            respuesta, inicio, fin = futuro.result()
            repetida = nombre == "replay"
            assert (respuesta.json()["id"] == confirmada.json()["id"]) == repetida
            assert (respuesta.headers.get("Idempotent-Replayed") == "true") == repetida
            salida[nombre] = {
                "http": respuesta.status_code, "desde_post_s": round(fin - inicio, 4),
                "escritor_retenido_desde_post_s": round(max(0, fin_retencion - inicio), 4),
                "respondio_con_escritor_activo": fin < fin_retencion,
            }

        auditoria = cliente.get("/v1/auditoria", headers=credenciales["inspector"])
        assert auditoria.status_code == 200 and auditoria.json()["recibidos"] == 2
        salida.update(bloqueo_s=round(fin_retencion - inicio_bloqueo, 4), incidentes=2)
    return salida


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retencion", type=float, default=2.45)
    args = parser.parse_args()
    if not isfinite(args.retencion) or not 0 < args.retencion < 8:
        parser.error("la retención debe estar entre 0 y 8 segundos")
    logging.disable(logging.CRITICAL)
    with TemporaryDirectory(prefix="p08-replay-") as temporal:
        print(json.dumps(medir(Path(temporal) / "p08.sqlite", args.retencion), ensure_ascii=False))


if __name__ == "__main__":
    main()
