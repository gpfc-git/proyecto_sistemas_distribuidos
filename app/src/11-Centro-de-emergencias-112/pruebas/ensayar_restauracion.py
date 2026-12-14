"""Reproduce una copia WAL y un arranque restaurado del P08 con datos sintéticos."""
import json
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from copia_sqlite import TABLAS, copiar
from demo_profesor import CARPETA, alta, bloquear_red, preparar_cabeceras


def volcar_contenido(ruta):
    with closing(sqlite3.connect(ruta.as_uri() + "?mode=ro", uri=True)) as conexion:
        return {
            tabla: conexion.execute(f"SELECT * FROM {tabla} ORDER BY rowid").fetchall()
            for tabla in TABLAS
        }


def ensayar(temporal):
    origen = temporal / "origen.sqlite"
    copia = temporal / "copia.sqlite"
    restaurada = temporal / "restaurada.sqlite"
    os.environ.update(
        DB_RUTA=str(origen), DOMINIO_CARPETA=CARPETA.name,
        SERVICIO="emergencias", PAREJA="P08", CIUDAD_JSON="",
        IDENTIDAD_URL="https://identidad.invalid", URL_HOSPITAL="",
        URL_NOTIFICACIONES="https://notificaciones.invalid",
    )
    from app import config, dominio  # Registra el paquete equipo.
    from equipo import autenticacion, cola, integraciones, outbox, web, worker

    cabeceras = preparar_cabeceras(autenticacion)
    ciudadano = cabeceras["ciudadano"]
    with patch.object(config, "CIUDAD", {
        "identidad": "https://identidad.invalid", "notificaciones": "https://notificaciones.invalid",
    }), patch.object(httpx.HTTPTransport, "handle_request", bloquear_red), \
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", bloquear_red), \
            patch.object(outbox, "ejecutar", lambda parar: parar.wait()):
        with TestClient(web.app) as cliente, \
                closing(sqlite3.connect(origen, isolation_level=None)) as escritora, \
                closing(sqlite3.connect(origen, isolation_level=None)) as lectora:
            lectora.execute("BEGIN")
            assert lectora.execute("SELECT count(*) FROM incidentes").fetchone() == (0,)
            inicial = alta(cliente, ciudadano, "copia-asignada", 2)
            assert inicial.status_code == 201
            assert worker.procesar_siguiente(
                lambda _: integraciones.ResultadoAsignacion("asignado", "simulado", "referencia-sintetica"),
            )
            critica = alta(cliente, ciudadano, "copia-critica", 5)
            assert critica.status_code == 201
            reserva_critica = cola.reservar()
            assert reserva_critica.incidente_id == critica.json()["id"]
            assert cola.reprogramar(reserva_critica, demora_s=60)
            with patch.object(cola, "time", return_value=reserva_critica.creado + 4):
                assert cola.escalar_criticos() == [reserva_critica.incidente_id]
            activa = alta(cliente, ciudadano, "copia-reservada", 3)
            assert activa.status_code == 201
            reserva_activa = cola.reservar(duracion_s=6)
            assert reserva_activa.incidente_id == activa.json()["id"]

            esperado = volcar_contenido(origen)
            assert Path(str(origen) + "-wal").stat().st_size > 32
            escritora.execute("BEGIN IMMEDIATE")
            try:
                # La copia debe incluir los commits del WAL y excluir esta escritura sin commit.
                escritora.execute("UPDATE incidentes SET estado = 'cerrado'")
                resumen = copiar(origen, copia)
            finally:
                escritora.execute("ROLLBACK")
            posterior = alta(cliente, ciudadano, "posterior-a-la-copia", 1)
            assert posterior.status_code == 201

        assert copiar(copia, restaurada) == resumen
        assert esperado == volcar_contenido(copia) == volcar_contenido(restaurada)
        assert restaurada.stat().st_mode & 0o777 == 0o600
        try:
            copiar(origen, restaurada)
        except FileExistsError:
            assert volcar_contenido(restaurada) == esperado
        else:
            raise AssertionError("El destino existente se debe conservar")

        with patch.object(config, "DB_RUTA", str(restaurada)), TestClient(web.app) as cliente:
            respuesta = cliente.get("/v1/auditoria", headers=cabeceras["inspector"])
            assert respuesta.status_code == 200
            contadores = respuesta.json()
            assert {k: contadores[k] for k in ("recibidos", "asignados", "pendientes", "cerrados")} == {
                "recibidos": 3, "asignados": 1, "pendientes": 2, "cerrados": 0,
            }
            replay = alta(cliente, ciudadano, "copia-asignada", 2)
            assert replay.status_code == 201 and replay.json() == inicial.json()
            assert replay.headers["Idempotent-Replayed"] == "true"
            assert cliente.get("/v1/incidentes/" + posterior.json()["id"], headers=ciudadano).status_code == 404

            with patch.object(cola, "time", return_value=reserva_activa.vence_en + 0.01):
                recuperada = cola.reservar()
                assert recuperada.incidente_id == reserva_activa.incidente_id
                assert recuperada.intento == 2 and recuperada.token != reserva_activa.token
                assert not cola.confirmar_asignacion(reserva_activa)

            evento = esperado["outbox"][0]
            with patch.object(outbox.transporte, "llamar", return_value=httpx.Response(200)) as enviar:
                outbox.enviar_pendientes()
                args, kwargs = enviar.call_args
                assert enviar.call_count == 1 and args == ("notificaciones", "POST", "/v1/eventos")
                assert kwargs["clave"] == evento[0] == kwargs["json"]["id"]
            assert volcar_contenido(restaurada)["outbox"][0][-1] == 1

    print(json.dumps({
        "integridad": "ok", "filas": resumen, "auditoria": contadores,
        "replay_http": replay.status_code, "intento_recuperado": recuperada.intento,
        "outbox_reenviado_con_mismo_id": True,
    }, ensure_ascii=False))


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    with TemporaryDirectory(prefix="p08-restauracion-") as temporal:
        ensayar(Path(temporal))
