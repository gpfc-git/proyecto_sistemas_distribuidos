"""Arranque en frío de los procesos de P08 sobre un SQLite compartido."""

import os
import sqlite3
import sys
from contextlib import closing
from importlib import import_module
from multiprocessing import get_context
from unittest.mock import patch

import pytest

CARPETA = "11-Centro-de-emergencias-112"
PAQUETE = f"app.src.{CARPETA}"


def _arrancar(ruta, tipo, barrera):
    os.environ.update(
        DB_RUTA=str(ruta), DOMINIO_CARPETA=CARPETA, SERVICIO="emergencias", PAREJA="P08",
        CIUDAD_JSON=str(ruta.with_suffix(".json")), IDENTIDAD_URL="https://identidad.invalid", URL_HOSPITAL="", URL_NOTIFICACIONES="",
    )
    import httpx

    def sin_red(*args, **kwargs):
        raise AssertionError("El arranque de prueba no permite tráfico saliente")

    with patch.object(httpx.HTTPTransport, "handle_request", sin_red), \
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", sin_red):
        if tipo == "api":
            from fastapi.testclient import TestClient

            web = import_module(f"{PAQUETE}.web")
            barrera.wait(timeout=20)
            with TestClient(web.app) as cliente:
                assert cliente.get("/salud/vivo").status_code == 200
                assert cliente.get("/salud/listo").status_code == 200
        else:
            operacion = import_module(f"{PAQUETE}.operacion")

            def esquema_publicado(_parar):
                with closing(sqlite3.connect(ruta)) as c:
                    assert c.execute("SELECT COUNT(*) FROM cola_incidentes").fetchone() == (0,)

            bucle = operacion.worker if tipo == "worker" else operacion.vigilante
            with patch.object(sys, "argv", ["operacion", tipo]), patch.object(bucle, "ejecutar", esquema_publicado):
                barrera.wait(timeout=20)
                operacion.main()


@pytest.mark.parametrize("ronda", range(3))
def test_arranque_concurrente_api_worker_y_vigilante(tmp_path, ronda):
    ruta = tmp_path / f"fria-{ronda}.sqlite"
    ruta.with_suffix(".json").write_text('{"identidad":"https://identidad.invalid"}')
    ctx = get_context("spawn")
    tipos = ("api", "api", "api", "api", "worker", "vigilante")
    barrera = ctx.Barrier(len(tipos))
    procesos = [ctx.Process(target=_arrancar, args=(ruta, tipo, barrera), name=f"{tipo}-{n}")
                for n, tipo in enumerate(tipos)]
    iniciados = []
    try:
        for proceso in procesos:
            proceso.start()
            iniciados.append(proceso)
        for proceso in iniciados:
            proceso.join(timeout=30)
        assert [(p.name, p.exitcode) for p in iniciados if p.exitcode != 0] == []
    finally:
        for proceso in iniciados:
            if proceso.is_alive():
                proceso.terminate()
                proceso.join(timeout=5)
            proceso.close()
    with closing(sqlite3.connect(ruta)) as c:
        assert c.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        assert c.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchall() == [
            ("incidentes_encolar_al_crear",),
        ]
        for tabla in ("incidentes", "cola_incidentes", "idempotencia", "outbox", "eventos_recibidos"):
            assert c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone() == (0,)


def test_arranque_reintenta_un_bloqueo_real_y_cede_al_agotar_plazo(tmp_path, monkeypatch):
    inicio = import_module(f"{PAQUETE}.inicializacion")
    ruta = tmp_path / "bloqueada.sqlite"
    monkeypatch.setattr(inicio.config, "DB_RUTA", str(ruta))
    monkeypatch.setattr(inicio, "_PLAZO_S", 0.1)

    with closing(sqlite3.connect(ruta, isolation_level=None)) as lectora:
        lectora.execute("CREATE TABLE previa(id INTEGER)")
        lectora.execute("BEGIN")
        lectora.execute("SELECT * FROM previa").fetchall()
        with pytest.raises(sqlite3.OperationalError) as fallo:
            inicio.inicializar_sqlite("CREATE TABLE nueva(id INTEGER);")
        assert fallo.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
        assert lectora.execute("SELECT name FROM sqlite_schema WHERE name='nueva'").fetchone() is None

        def liberar(_demora):
            assert lectora.in_transaction
            lectora.execute("COMMIT")

        monkeypatch.setattr(inicio, "_PLAZO_S", 2)
        monkeypatch.setattr(inicio, "sleep", liberar)
        inicio.inicializar_sqlite("CREATE TABLE nueva(id INTEGER);")
        assert not lectora.in_transaction
        assert lectora.execute("SELECT COUNT(*) FROM nueva").fetchone() == (0,)


def test_arranque_revierte_el_esquema_y_propaga_errores_no_transitorios(tmp_path, monkeypatch):
    inicio = import_module(f"{PAQUETE}.inicializacion")
    ruta = tmp_path / "incompleta.sqlite"
    monkeypatch.setattr(inicio.config, "DB_RUTA", str(ruta))

    def sin_reintento(_demora):
        pytest.fail("Un error del esquema no debe reintentarse")

    monkeypatch.setattr(inicio, "sleep", sin_reintento)
    with pytest.raises(sqlite3.OperationalError, match="syntax error"):
        inicio.inicializar_sqlite("CREATE TABLE valida(id); CREATE TABLA incorrecta(id);")
    with closing(sqlite3.connect(ruta)) as c:
        assert c.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall() == []
