"""Integración local de la cola, los procesos y el panel con SQLite real."""

import json
import os
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from multiprocessing import get_context
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config
from app.comun import cliente, db, eventos
from tests.test_e11_fixtures import (  # noqa: F401
    aplicacion, base, cab, clave_rsa, cli, monkeypatch, nuevo, p08, red_bloqueada, reloj, sondeo_aislado,
)

PAQUETE = "app.src.11-Centro-de-emergencias-112"


@pytest.fixture
def piezas(p08):
    paquete = p08.__package__
    partes = [import_module(f"{paquete}.{nombre}") for nombre in ("worker", "vigilante", "panel")]
    return partes


def _confirmado(worker):
    return worker.integraciones.ResultadoAsignacion("asignado", "confirmado_en_mock", "reserva-ficticia")


def _fila(incidente):
    with db.lectura() as c:
        return dict(c.execute(
            """SELECT i.estado, i.creado, i.asignado_en, q.*
               FROM incidentes i JOIN cola_incidentes q ON q.incidente_id = i.id
               WHERE i.id = ?""", (incidente,),
        ).fetchone())


def test_critico_pasa_delante_de_500_leves(piezas, nuevo, reloj, cli, cab):
    worker, _, _ = piezas
    leves = [nuevo(1) for _ in range(500)]
    reloj.ahora += 1
    alta = cli.post(
        "/v1/incidentes", headers=cab(clave="critico-500"),
        json={"ubicacion": "Sector ficticio", "descripcion": "Prioridad", "gravedad": 5},
    )
    assert alta.status_code == 201
    critico = alta.json()["id"]
    tomadas = []

    def hospital(reserva):
        tomadas.append(reserva.incidente_id)
        return _confirmado(worker)

    assert worker.procesar_siguiente(hospital)
    assert tomadas == [critico]
    assert _fila(critico)["estado"] == "asignado"
    assert [worker.cola.reservar().incidente_id for _ in leves] == leves
    assert worker.cola.reservar() is None
    with db.lectura() as c:
        assert {f["id"] for f in c.execute("SELECT id FROM incidentes")} == set(leves) | {critico}
        assert c.execute("SELECT COUNT(*) FROM cola_incidentes").fetchone()[0] == 501
    assert eventos.pendientes() == 1
    auditoria = cli.get("/v1/auditoria", headers=cab(rol="inspector")).json()
    assert (auditoria["recibidos"], auditoria["asignados"], auditoria["pendientes"], auditoria["cerrados"]) == (
        501, 1, 500, 0,
    )


def test_ciclo_real_panel_outbox_y_auditoria(piezas, reloj, cab, cli, aplicacion, monkeypatch):
    worker, _, panel = piezas
    outbox = import_module(f"{PAQUETE}.outbox")
    monkeypatch.setattr(config, "IDENTIDAD_URL", "https://identidad.test")
    monkeypatch.setattr(config, "CIUDAD", {
        "identidad": "https://identidad.test", "notificaciones": "http://notificaciones.test",
    })
    monkeypatch.delenv("URL_NOTIFICACIONES", raising=False)
    vacio = panel.leer_estadisticas()
    assert vacio.pendientes == vacio.criticos_pendientes == vacio.asignaciones_con_tiempo == 0
    assert vacio.abiertos_por_gravedad == {}
    id_ = cli.post(
        "/v1/incidentes", headers=cab(clave="incidente-ficticio"),
        json={"ubicacion": "Sector ficticio", "descripcion": "Simulación", "gravedad": 5},
    ).json()["id"]

    app_panel = TestClient(aplicacion)
    # La ruta de producción se verifica aparte con el cargador real.
    resumen = panel.crear_router_panel(panel.leer_estadisticas)
    assert resumen.routes[0].endpoint().criticos_pendientes == 1

    def confirmar(reserva):
        assert reserva.incidente_id == id_
        # Otro escritor puede abrir y cerrar su propia transacción durante la llamada.
        with db.transaccion() as c:
            assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
        return _confirmado(worker)

    reloj.ahora += 1.75
    assert worker.procesar_siguiente(confirmar)
    assert not worker.procesar_siguiente(confirmar)
    assert app_panel.get(f"/v1/incidentes/{id_}", headers=cab()).json()["estado"] == "asignado"
    auditoria = cli.get("/v1/auditoria", headers=cab(rol="inspector")).json()
    assert auditoria["recibidos"] == auditoria["asignados"] == 1
    assert auditoria["pendientes"] == auditoria["cerrados"] == 0
    foto = resumen.routes[0].endpoint()
    assert foto.tiempo_medio_asignacion_segundos == 1.75
    assert foto.abiertos_por_gravedad[5] == 1
    assert foto.pendientes == foto.criticos_pendientes == 0

    llamadas = []
    efectos = []

    def destino(servicio, metodo, ruta, *, json, clave):
        assert (servicio, metodo, ruta) == ("notificaciones", "POST", "/v1/eventos")
        assert json["tipo"] == "incidente.asignado"
        assert json["datos"] == {
            "incidente_id": id_, "gravedad": 5, "llamante": "dueno-prueba", "prioridad": "alta",
        }
        assert json["id"] == clave
        llamadas.append(clave)
        if len(llamadas) == 1:
            raise httpx.ConnectError("P02 caído")
        with db.transaccion() as c:
            if eventos.registrar_recibido(c, json):
                efectos.append(clave)
        if len(llamadas) == 2:
            raise httpx.ReadTimeout("acuse perdido")
        return httpx.Response(200)

    horas = [time.time()]
    monkeypatch.setattr(eventos.time, "time", lambda: horas[0])
    monkeypatch.setattr(outbox.transporte, "llamar", destino)
    for avance in (0, 1, 2):
        horas[0] += avance
        outbox.enviar_pendientes()
    assert len(llamadas) == 3 and set(llamadas) == set(efectos) and len(efectos) == 1
    assert eventos.pendientes() == 0


def test_worker_prioridad_fifo_caida_y_recuperacion(piezas, nuevo, reloj, monkeypatch):
    worker, _, _ = piezas
    leve, critico_1, critico_2 = [nuevo(g) for g in (1, 5, 5)]
    monkeypatch.setenv("URL_HOSPITAL", "https://hospital.test")
    monkeypatch.setattr(config, "IDENTIDAD_URL", "https://identidad.test")
    monkeypatch.setattr(config, "CIUDAD", {"identidad": "https://identidad.test", "hospital": "http://hospital.test"})
    monkeypatch.setattr(cliente, "_circuitos", {})
    orden = []
    disponible = False

    def hospital(*args, **kwargs):
        if not disponible:
            raise httpx.ConnectError("Hospital caído")
        return httpx.Response(200, json={"urgencias": 2})

    def asignar(reserva):
        orden.append(reserva.incidente_id)
        return worker.integraciones.asignar(reserva)

    monkeypatch.setattr(worker.integraciones.transporte, "llamar", hospital)
    for _ in range(3):
        assert worker.procesar_siguiente(asignar)
    assert orden == [critico_1, critico_2, leve]
    assert not worker.procesar_siguiente(asignar)
    assert all(_fila(i)["estado"] == "recibido" for i in orden)
    disponible = True
    reloj.ahora += 1
    assert worker.procesar_siguiente(asignar)
    fila = _fila(critico_1)
    assert fila["intentos"] == 2 and fila["token_reserva"] is None
    assert fila["estado"] == "recibido" and eventos.pendientes() == 0


def test_worker_concurrente_recupera_reserva_y_rechaza_confirmacion_obsoleta(p08, piezas, nuevo, reloj):
    worker, _, _ = piezas
    id_ = nuevo(5)
    entro = Event()
    reanudar = Event()

    def lenta(reserva):
        entro.set()
        assert reanudar.wait(4)
        return _confirmado(worker)

    with ThreadPoolExecutor(2) as pool:
        primero = pool.submit(worker.procesar_siguiente, lenta)
        try:
            assert entro.wait(4)
            assert not worker.procesar_siguiente(lambda _: pytest.fail("Reserva vigente"))
            reloj.ahora += 6.1
            segundo = pool.submit(worker.procesar_siguiente, lambda _: _confirmado(worker))
            assert segundo.result(4)
        finally:
            reanudar.set()
        assert primero.result(4)
    assert _fila(id_)["intentos"] == 2 and _fila(id_)["estado"] == "asignado"
    assert eventos.pendientes() == 1
    assert not p08.cola.escalar_criticos()


@pytest.mark.parametrize("habilitado", [False, True])
def test_confirmacion_encola_aviso_hospital_solo_si_habilitado(piezas, cli, cab, monkeypatch, habilitado):
    worker, _, _ = piezas
    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1" if habilitado else "0")
    monkeypatch.setattr(config, "SERVICIO", "emergencias")
    alta = cli.post(
        "/v1/incidentes", headers=cab(clave="incidente-sintetico-p06"),
        json={"ubicacion": "Sector ficticio", "descripcion": "Simulación", "gravedad": 5},
    )
    assert alta.status_code == 201
    incidente_id = alta.json()["id"]

    assert worker.procesar_siguiente(lambda _: _confirmado(worker))
    assert _fila(incidente_id)["estado"] == "asignado"
    assert not worker.procesar_siguiente(lambda _: _confirmado(worker))

    with db.lectura() as c:
        filas = c.execute("SELECT id, destino, cuerpo FROM outbox").fetchall()

    destinos = {"notificaciones"}
    if habilitado:
        destinos.add("hospital")
    assert len(filas) == len(destinos) == len({fila["id"] for fila in filas})
    assert {fila["destino"] for fila in filas} == destinos
    for fila in filas:
        cuerpo = json.loads(fila["cuerpo"])
        assert cuerpo["id"] == fila["id"]
        assert cuerpo["origen"] == "emergencias"
        assert cuerpo["tipo"] == "incidente.asignado"
        assert cuerpo["datos"] == {
            "incidente_id": incidente_id, "llamante": "dueno-prueba", "gravedad": 5, "prioridad": "alta",
        }


@pytest.mark.parametrize("destino_fallido", ["notificaciones", "hospital"])
def test_error_en_outbox_revierte_asignacion_y_reprograma(piezas, nuevo, monkeypatch, destino_fallido):
    worker, _, _ = piezas
    id_ = nuevo(3)
    publicar = eventos.publicar
    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1")

    def fallo(c, destino, tipo, datos):
        evento_id = publicar(c, destino, tipo, datos)
        if destino == destino_fallido:
            raise RuntimeError("Escritura de aviso fallida")
        return evento_id

    monkeypatch.setattr(eventos, "publicar", fallo)
    assert worker.procesar_siguiente(lambda _: _confirmado(worker))
    assert _fila(id_)["estado"] == "recibido"
    assert _fila(id_)["token_reserva"] is None
    assert eventos.pendientes() == 0
    assert not worker.procesar_siguiente(lambda _: _confirmado(worker))


def test_vigilante_real_bajo_hospital_lento_y_concurrencia(piezas, cli, cab):
    worker, vigilante, _ = piezas
    parar = Event()
    lento = Event()
    fin_red = Event()
    altas = {}

    def hospital(_):
        lento.set()
        fin_red.wait(6)
        return worker.integraciones.ResultadoAsignacion("fallo_controlado", "timeout_simulado")

    for i in range(4):
        inicio = time.time()
        respuesta = cli.post("/v1/incidentes", headers=cab(clave=f"critico-{i}"), json={
            "ubicacion": "Sector ficticio", "descripcion": "Simulación", "gravedad": 5,
        })
        assert respuesta.status_code == 201
        altas[respuesta.json()["id"]] = inicio

    with ThreadPoolExecutor(3) as pool:
        intento = pool.submit(worker.procesar_siguiente, hospital)
        vigilantes = [pool.submit(vigilante.ejecutar, parar) for _ in range(2)]
        try:
            assert lento.wait(2)
            limite = time.monotonic() + 6
            while time.monotonic() < limite:
                filas = {i: _fila(i) for i in altas}
                if all(f["escalado_en"] is not None for f in filas.values()):
                    break
                time.sleep(0.02)
            tiempos = [f["escalado_en"] - altas[i] for i, f in filas.items()]
            print("Escalado real HTTP a marca, segundos:", [round(t, 3) for t in tiempos])
            assert all(3 <= t < 5 for t in tiempos)
            assert all(f["estado"] == "recibido" for f in filas.values())
            assert not intento.done()
        finally:
            parar.set()
            fin_red.set()
        assert intento.result(2)
        for futuro in vigilantes:
            futuro.result(2)
    assert vigilante.revisar_criticos() == []
    assert all(_fila(i)["escalado_en"] == f["escalado_en"] for i, f in filas.items())


def test_vigilante_anticipa_solo_despues_de_reprogramar(piezas, nuevo, reloj):
    worker, vigilante, _ = piezas
    reprogramado, en_curso, asignado = (nuevo(5) for _ in range(3))
    reserva = worker.cola.reservar()
    assert reserva.incidente_id == reprogramado
    assert worker.cola.reprogramar(reserva, demora_s=20)
    assert worker.cola.reservar().incidente_id == en_curso
    assert worker.procesar_siguiente(lambda _: _confirmado(worker))

    reloj.ahora = 1001.99
    assert vigilante.revisar_criticos() == []
    reloj.ahora = 1002
    assert vigilante.revisar_criticos() == [reprogramado]
    assert _fila(reprogramado)["estado"] == "recibido"
    assert _fila(reprogramado)["escalado_en"] == 1002
    assert _fila(reprogramado)["disponible_en"] == 1020
    assert _fila(asignado)["estado"] == "asignado"
    assert _fila(asignado)["escalado_en"] is None
    assert eventos.pendientes() == 1
    reloj.ahora = 1003
    assert vigilante.revisar_criticos() == [en_curso]
    assert _fila(reprogramado)["escalado_en"] == 1002


def test_contencion_sqlite_impide_escalar_a_tiempo(piezas, nuevo):
    _, vigilante, _ = piezas
    id_ = nuevo(5)
    with db.transaccion() as c:
        ahora = time.time()
        c.execute("UPDATE incidentes SET creado = ? WHERE id = ?", (ahora - 4.9, id_))
        c.execute("UPDATE cola_incidentes SET vence_critico_en = ? WHERE incidente_id = ?", (ahora + 0.1, id_))
    with db.transaccion():
        inicio = time.monotonic()
        with pytest.raises(sqlite3.OperationalError) as error:
            vigilante.revisar_criticos()
        assert error.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
        assert time.monotonic() - inicio < 1
        assert _fila(id_)["escalado_en"] is None
        time.sleep(0.25)
    assert vigilante.revisar_criticos() == [id_]
    assert vigilante.revisar_criticos() == []
    fila = _fila(id_)
    medicion = fila["escalado_en"] - fila["creado"]
    print(f"Escalado con bloqueo de escritura, edad inicial preparatoria de 4.9 s: {medicion:.3f} s")
    assert medicion >= 5


def test_worker_reintenta_despues_de_sqlite_busy(piezas, nuevo, monkeypatch):
    worker, _, _ = piezas
    id_ = nuevo(4)
    parar = Event()
    ocupado = Event()
    reservar = worker.cola.reservar
    procesar = worker.procesar_siguiente

    def reserva_observada(**kwargs):
        try:
            return reservar(**kwargs)
        except sqlite3.OperationalError as error:
            if worker.cola.es_contencion(error):
                ocupado.set()
            raise

    def confirmado(reserva):
        assert reserva.incidente_id == id_
        parar.set()
        return _confirmado(worker)

    monkeypatch.setattr(worker.cola, "reservar", reserva_observada)
    monkeypatch.setattr(worker, "procesar_siguiente", lambda: procesar(confirmado))
    with ThreadPoolExecutor(1) as pool:
        try:
            with db.transaccion():
                futuro = pool.submit(worker.ejecutar, parar)
                assert ocupado.wait(2)
            assert parar.wait(2)
            futuro.result(2)
        finally:
            parar.set()
    assert _fila(id_)["estado"] == "asignado"
    assert _fila(id_)["intentos"] == eventos.pendientes() == 1


@pytest.mark.parametrize("minusculas", [False, True], ids=["proxy-mayusculas", "proxy-minusculas"])
def test_web_p08_ignora_proxies_jwks_y_documenta_bearer(base, nuevo, tmp_path, minusculas):
    incidente = nuevo(5)
    catalogo = tmp_path / "ciudad.json"
    catalogo.write_text(json.dumps({"identidad": "https://identidad.test"}))
    variables_proxy = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}
    entorno = {clave: valor for clave, valor in os.environ.items() if clave.upper() not in variables_proxy}
    for variable in variables_proxy - {"NO_PROXY"}:
        entorno[variable.lower() if minusculas else variable] = "http://proxy-heredado.invalid:8888"
    codigo = """
import importlib, json, os, ssl, sys, time
from unittest.mock import patch

import httpx
import jwt
from fastapi.testclient import TestClient

from dev import identidad_falsa

web = importlib.import_module('app.src.11-Centro-de-emergencias-112.web')
os.environ["URL_NOTIFICACIONES"] = "http://publico.invalid"
try:
    with TestClient(web.app):
        raise AssertionError("El outbox no debe arrancar con HTTP público")
except RuntimeError as error:
    assert "URL_NOTIFICACIONES" in str(error)
del os.environ["URL_NOTIFICACIONES"]
identidad = TestClient(identidad_falsa.app)
token = jwt.encode({'sub': 'inspector-sintetico', 'rol': 'inspector', 'exp': int(time.time()) + 60},
                   identidad_falsa.CLAVE, algorithm='RS256', headers={'kid': identidad_falsa.KID})
headers = {'Authorization': 'Bearer ' + token}
ruta = '/v1/panel'
crear_transporte = httpx.HTTPTransport.__init__
transportes = []
peticiones = []

def observar_transporte(self, *args, **kwargs):
    transportes.append(kwargs.get('proxy'))
    crear_transporte(self, *args, **kwargs)

def responder_jwks(self, peticion):
    tls = self._pool._ssl_context
    assert tls.verify_mode == ssl.CERT_REQUIRED and tls.check_hostname
    peticiones.append((peticion.method, str(peticion.url)))
    claves = identidad.get('/.well-known/jwks.json').json()
    return httpx.Response(200, json=claves)

with (
    patch.object(httpx.HTTPTransport, '__init__', observar_transporte),
    patch.object(httpx.HTTPTransport, 'handle_request', responder_jwks),
    TestClient(web.app) as cliente,
):
    auditoria = cliente.get('/v1/auditoria', headers=headers)
    r = cliente.get(ruta, headers=headers)
    assert cliente.get(f'/v1/incidentes/{sys.argv[1]}', headers=headers).status_code == 200
    evento = {'id': 'evento-sintetico', 'tipo': 'prueba', 'origen': 'sintetico', 'datos': {}}
    assert cliente.post('/v1/eventos', headers=headers, json=evento).status_code == 200
    openapi = cliente.get('/openapi.json').json()
assert auditoria.status_code == 200
assert transportes == [None]
assert peticiones == [('GET', 'https://identidad.test/.well-known/jwks.json')]
print(json.dumps([r.status_code, r.json(), openapi['paths'][ruta]['get']['security'],
                  '/v1/incidentes' in openapi['paths']]))
"""
    resultado = subprocess.run(
        [sys.executable, "-B", "-c", codigo, incidente], check=True, capture_output=True, text=True, timeout=15,
        env={**entorno, "DOMINIO_CARPETA": "11-Centro-de-emergencias-112", "DB_RUTA": str(base),
             "CIUDAD_JSON": str(catalogo), "IDENTIDAD_URL": "https://identidad.test",
             "URL_HOSPITAL": ""},
    )
    codigo_http, panel, seguridad, incidentes = json.loads(resultado.stdout.splitlines()[-1])
    assert codigo_http == 200 and panel["criticos_pendientes"] == 1
    assert panel["tiempo_medio_asignacion_segundos"] is None
    assert seguridad == [{"bearer": []}] and incidentes


def _vigilante_proceso(ruta, detener, aviso):
    from app import config

    config.DB_RUTA = ruta
    config.SERVICIO = "emergencias"
    operacion = import_module(f"{PAQUETE}.operacion")
    ejecutar = operacion.vigilante.ejecutar

    def avisar_y_ejecutar(parar):
        with aviso:
            aviso.send("listo")
        ejecutar(parar)

    # El punto de entrada inicializa el esquema antes de anunciar que puede trabajar.
    operacion.Event = lambda: detener
    operacion.vigilante.ejecutar = avisar_y_ejecutar
    sys.argv = ["operacion", "vigilante"]
    operacion.main()


def test_vigilante_reinicia_proceso_y_conserva_escalados(base, nuevo):
    contexto = get_context("spawn")

    def critico_listo():
        id_ = nuevo(5)
        with db.transaccion() as c:
            c.execute("UPDATE cola_incidentes SET vence_critico_en = ? WHERE incidente_id = ?",
                      (time.time(), id_))
        return id_

    def arrancar_y_escalar(id_):
        detener = contexto.Event()
        receptor, emisor = contexto.Pipe(duplex=False)
        proceso = contexto.Process(target=_vigilante_proceso, args=(str(base), detener, emisor))
        with receptor:
            with emisor:
                proceso.start()
            try:
                assert receptor.poll(25), f"El vigilante no avisó de su arranque (salida {proceso.exitcode})"
                assert receptor.recv() == "listo"
                hasta = time.monotonic() + 8
                while proceso.is_alive() and time.monotonic() < hasta:
                    marca = _fila(id_)["escalado_en"]
                    if marca is not None:
                        return marca
                    time.sleep(0.03)
                pytest.fail("El vigilante no persistió el escalado")
            finally:
                # La parada cooperativa permite terminar con código 0 también con spawn.
                detener.set()
                proceso.join(timeout=10)
                if proceso.is_alive():
                    proceso.kill()
                    proceso.join(timeout=10)
                codigo = proceso.exitcode
                if codigo is not None:
                    proceso.close()
                assert codigo == 0, f"El vigilante terminó con código {codigo}"

    primero = critico_listo()
    marca = arrancar_y_escalar(primero)
    segundo = critico_listo()
    assert arrancar_y_escalar(segundo) >= marca
    assert _fila(primero)["escalado_en"] == marca
