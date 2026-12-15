import io
import json
import logging
import sqlite3
from pathlib import Path
from importlib import import_module

from fastapi.testclient import TestClient

from app import config, dominio
from app.comun import cliente, db, proteccion, registro
from app import main
from tests.test_e11_fixtures import monkeypatch, red_bloqueada, sondeo_aislado  # noqa: F401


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


def test_nginx_preserva_limites_y_solo_reselecciona_lecturas_rapidas():
    raiz = Path(__file__).resolve().parents[1]
    carpeta = raiz / "app/src/11-Centro-de-emergencias-112"
    comun = (raiz / "nginx.conf").read_text()
    p08 = (carpeta / "nginx.p08.conf").read_text()

    def limites(texto):
        return [linea.split("#", 1)[0].strip() for linea in texto.splitlines()
                if linea.strip().startswith(("limit_", "client_", "keepalive", "least_conn"))]

    assert limites(p08) == limites(comun)
    for directiva in (
        "proxy_set_header Host api;", 'proxy_set_header Connection "";',
        "proxy_set_header X-Request-Id $request_id;", "proxy_http_version 1.1;",
        "zone api_p08 64k;", "server api:8000 resolve max_fails=1 fail_timeout=5s;",
        "resolver 127.0.0.11 valid=1s ipv6=off;",
        "proxy_connect_timeout 300ms;", "proxy_next_upstream_tries 2;",
        "proxy_next_upstream_timeout 1s;", "proxy_next_upstream error timeout;",
        "proxy_read_timeout 2s;", "proxy_read_timeout 5s;",
        "error_page 502 = $p08_error_502;", "error_page 504 = $p08_error_504;",
        "proxy_intercept_errors off;", "recursive_error_pages off;",
        "default @p08_502;", "default @p08_504;", "proxy_pass http://$p08_destino;",
        "location @p08_502 { return 502; }", "location @p08_504 { return 504; }",
    ):
        assert directiva in p08
    assert p08.count("~^(GET|HEAD):0[.] @p08_lectura;") == 2
    assert "non_idempotent" not in p08


def test_sondas_distinguen_fallos_y_guardan_intentos_y_recuperacion(tmp_path):
    sondas = import_module("app.src.11-Centro-de-emergencias-112.pruebas.sondas_nginx")
    rid = "4" * 32
    assert sondas.interpretar(f"HTTP/1.1 200 OK\n  X-Request-Id: {rid}\n") == (200, rid)
    assert sondas.interpretar("wget: server returned error: HTTP/1.1 504 Gateway Timeout") == (504, None)
    assert sondas.interpretar("wget: timed out") == (0, None)
    archivo = tmp_path / "sondas.jsonl"
    log = tmp_path / "nginx.log"
    sondas.anotar(archivo, {"fase": "inicio_rotacion", "fin": 10})
    for estado in (200, 502, 504, 0):
        sondas.anotar(archivo, {"fase": "retirada", "estado": estado, "ms": 301, "id": rid if estado == 200 else None})
    sondas.anotar(archivo, {"fase": "rotacion_estable", "fin": 11.25})
    sondas.anotar(log, {"id": rid, "upstream": "api-a:8000, api-b:8000", "estados_upstream": "504, 200",
                       "conexion": "-, 0.001", "cabecera": "-, 0.012"})
    assert sondas.resumen(archivo, log)
    resultado = json.loads((tmp_path / "resultado-ha.json").read_text())
    assert resultado["resumen"] == {"total": 4, "200": 1, "502": 1, "504": 1, "otros": 1,
                                    "max_ms": 301, "200_fuera_de_5s": 0, "recuperacion_ms": 1250}
    assert resultado["sondas"][0]["estados_upstream"] == "504, 200"
    assert resultado["por_fase"]["retirada"] == {"200": 1, "502": 1, "504": 1, "0": 1}
    sondas.anotar(archivo, {"fase": "retirada", "estado": 200, "ms": 5001, "id": None})
    assert not sondas.resumen(archivo, log)
