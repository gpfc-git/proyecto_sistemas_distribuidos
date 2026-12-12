import io
import json
import logging
import sqlite3

from fastapi.testclient import TestClient

from app import config, dominio
from app.comun import cliente, db, proteccion, registro
from app import main
from tests.test_e11_fixtures import monkeypatch, red_bloqueada  # noqa: F401

pytest_plugins = ("tests.test_e11_sondeo",)


def test_salud_y_metricas_comunes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "salud.sqlite"))
    monkeypatch.setattr(dominio, "DEPENDENCIAS", ["hospital", "notificaciones", "identidad"])
    monkeypatch.setattr(cliente, "_circuitos", {})
    metricas_locales = proteccion.Metricas()
    monkeypatch.setattr(proteccion, "METRICAS", metricas_locales)
    monkeypatch.setattr(main, "METRICAS", metricas_locales)
    db.crear_esquema()
    for _ in range(5):
        cliente.circuito("hospital").fallo()

    prueba = TestClient(main.app)
    assert prueba.get("/salud/vivo").json() == {"estado": "vivo"}
    listo = prueba.get("/salud/listo")
    assert listo.status_code == 200
    assert listo.json()["dependencias"]["hospital"] == "abierto"
    info = prueba.get("/info")
    assert info.status_code == 200
    assert info.json().keys() == {"servicio", "pareja", "version", "dependencias"}
    assert info.json()["dependencias"] == dominio.DEPENDENCIAS

    def sqlite_caido():
        raise sqlite3.OperationalError("fallo simulado")

    with monkeypatch.context() as fallo:
        fallo.setattr(db, "lectura", sqlite_caido)
        assert prueba.get("/salud/vivo").status_code == 200
        degradado = prueba.get("/salud/listo")
        assert degradado.status_code == 503
        assert degradado.headers["retry-after"] == "5"

    metricas = prueba.get("/metricas").json()
    assert metricas["peticiones"] == 5
    assert metricas["errores_5xx"] == 1
    assert metricas["en_curso"] == 1
    assert 0 <= metricas["p50_ms"] <= metricas["p99_ms"]
    assert metricas["eventos_pendientes"] == 0


def test_429_y_registro_json_comunes(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="http")
    reloj = [100.0]
    monkeypatch.setattr(proteccion, "CUBETA", proteccion.Cubeta(20))
    monkeypatch.setattr(proteccion.time, "time", lambda: reloj[0])
    salida = io.StringIO()
    handler = logging.StreamHandler(salida)
    handler.setFormatter(registro.FormatoJSON())
    logger = logging.getLogger("http")
    logger.addHandler(handler)
    prueba = TestClient(main.app)
    try:
        # La cubeta actual permite 40 peticiones iniciales y repone 20 por segundo.
        for _ in range(40):
            respuesta = prueba.get("/v1/auditoria", headers={"X-Request-Id": "id-sintetico"})
            assert respuesta.status_code == 401
            assert respuesta.headers["x-request-id"] == "id-sintetico"
        limitada = prueba.get("/v1/auditoria")
        assert limitada.status_code == 429
        assert limitada.headers["retry-after"] == "1"
        reloj[0] += 1
        for _ in range(20):
            assert prueba.get("/v1/auditoria").status_code == 401
        assert prueba.get("/v1/auditoria").status_code == 429
    finally:
        logger.removeHandler(handler)
    registro_json = json.loads(salida.getvalue().splitlines()[0])
    assert registro_json["id_peticion"] == "id-sintetico"
    assert registro_json["ruta"] == "/v1/auditoria"
    assert registro_json["codigo"] == 401
