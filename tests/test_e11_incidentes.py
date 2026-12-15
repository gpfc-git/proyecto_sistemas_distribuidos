import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from multiprocessing import get_context
from threading import Barrier
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.comun import db, proteccion
from tests.test_e11_fixtures import (  # noqa: F401
    aplicacion, base, cab, clave_rsa, cli, monkeypatch, nuevo, p08, red_bloqueada, reloj, sondeo_aislado,
)

RUTA = "/v1/incidentes"
CUERPO = {"ubicacion": "Sector ficticio", "gravedad": 5, "descripcion": "Simulación"}


def test_exportaciones(p08):
    assert set(p08.DEPENDENCIAS) == {"identidad", "hospital", "notificaciones"}
    assert len(p08.DEPENDENCIAS) == 3
    assert "CREATE TABLE IF NOT EXISTS cola_incidentes" in p08.ESQUEMA
    assert isinstance(p08.router, APIRouter)
    assert callable(p08.auditoria)
    assert callable(p08.al_recibir_evento)


def test_openapi_publica_seguridad_y_codigos_del_contrato(cli):
    esquema = cli.get("/openapi.json").json()
    assert esquema["components"]["securitySchemes"]["bearer"]["scheme"] == "bearer"
    alta = esquema["paths"][RUTA]["post"]
    consulta = esquema["paths"][f"{RUTA}/{{id}}"]["get"]
    assert alta["security"] == consulta["security"] == [{"bearer": []}]
    assert set(alta["responses"]) == {"201", "400", "401", "403", "404", "409", "413", "429", "503"}
    assert set(consulta["responses"]) == {"200", "400", "401", "403", "404", "429", "503"}
    (clave,) = alta["parameters"]
    assert clave["name"] == "Idempotency-Key" and clave["required"] and clave["schema"]["maxLength"] == 100
    ref = alta["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    cuerpo = esquema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
    assert set(cuerpo["required"]) == set(CUERPO) and cuerpo["additionalProperties"] is False


@pytest.mark.parametrize("rol", ["ciudadano", "servicio"])
def test_creacion_persiste_incidente_y_cola(cli, cab, rol):
    cuerpo = {"ubicacion": "á" * 200, "gravedad": 1, "descripcion": "x"}
    r = cli.post(RUTA, json=cuerpo, headers=cab(rol=rol, clave="a" * 100))
    assert r.status_code == 201
    assert r.json() == {"id": r.json()["id"], "estado": "recibido"}
    with db.lectura() as c:
        fila = c.execute(
            """SELECT i.dueno, i.ubicacion, i.gravedad, i.descripcion, q.intentos
               FROM incidentes i JOIN cola_incidentes q ON q.incidente_id = i.id WHERE i.id = ?""",
            (r.json()["id"],),
        ).fetchone()
    assert dict(fila) == {"dueno": "dueno-prueba", **cuerpo, "intentos": 0}


@pytest.mark.parametrize("cuerpo", [
    {}, {"ubicacion": "x", "gravedad": 5}, {"ubicacion": "x", "descripcion": "y"},
    {"gravedad": 5, "descripcion": "y"}, CUERPO | {"extra": 1}, CUERPO | {"gravedad": True},
    CUERPO | {"gravedad": "5"}, CUERPO | {"gravedad": 5.0}, CUERPO | {"gravedad": 0},
    CUERPO | {"gravedad": 6}, CUERPO | {"ubicacion": ""}, CUERPO | {"ubicacion": "á" * 201},
    CUERPO | {"descripcion": ""}, CUERPO | {"descripcion": "x" * 201}, CUERPO | {"descripcion": 1},
])
def test_cuerpo_invalido(cli, cab, cuerpo):
    r = cli.post(RUTA, json=cuerpo, headers=cab(clave="alta"))
    assert r.status_code == 400
    assert {"error", "detalle"} == r.json().keys()
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM incidentes").fetchone()[0] == 0


@pytest.mark.parametrize("clave", [None, "", "x" * 101])
def test_clave_invalida(cli, cab, clave):
    assert cli.post(RUTA, json=CUERPO, headers=cab(clave=clave)).status_code == 400


def test_error_de_validacion_sin_datos_de_entrada(cli, cab):
    dato = "campo-sintetico-privado"
    r = cli.post(RUTA, json=CUERPO | {"descripcion": dato * 20}, headers=cab(clave="alta"))
    assert r.status_code == 400
    assert dato not in r.text


def test_limite_del_cuerpo_sin_content_length(cli, cab):
    fragmentos = [b'{"ubicacion":"', b"x" * (64 * 1024), b'","gravedad":5,"descripcion":"x"}']
    headers = cab(clave="alta") | {"Content-Type": "application/json"}
    r = cli.post(RUTA, content=iter(fragmentos), headers=headers)
    assert "content-length" not in r.request.headers
    assert r.status_code == 413


def test_autenticacion_y_rol_del_alta(cli, cab):
    sin_token = cli.post(RUTA, json=CUERPO, headers={"Idempotency-Key": "alta"})
    assert sin_token.status_code == 401 and sin_token.headers["WWW-Authenticate"] == "Bearer"
    assert cli.post(RUTA, json=CUERPO, headers=cab(clave="alta", expira_en=-10)).status_code == 401
    headers = cab(clave="alta")
    inicio, firma = headers["Authorization"].rsplit(".", 1)
    headers["Authorization"] = f"{inicio}.{'B' if firma[0] == 'A' else 'A'}{firma[1:]}"
    assert cli.post(RUTA, json=CUERPO, headers=headers).status_code == 401
    assert cli.post(RUTA, json=CUERPO, headers=cab(rol="inspector", clave="alta")).status_code == 403


def test_esquema_http_bearer_ignora_mayusculas(cli, cab):
    headers = cab(clave="alta")
    headers["Authorization"] = headers["Authorization"].replace("Bearer ", "bEaReR ", 1)
    assert cli.post(RUTA, json=CUERPO, headers=headers).status_code == 201


def test_consulta_por_propietario_o_inspector(cli, cab):
    alta = cli.post(RUTA, json=CUERPO, headers=cab(clave="alta"))
    assert alta.status_code == 201
    incidente = alta.json()
    ruta = f"{RUTA}/{incidente['id']}"
    for autorizado in (cab(), cab("inspector-prueba", "inspector")):
        r = cli.get(ruta, headers=autorizado)
        assert r.status_code == 200 and r.json() == incidente
    assert cli.get(ruta, headers=cab("otro", "servicio")).status_code == 403
    assert cli.get(ruta).status_code == 401
    assert cli.get(f"{RUTA}/inexistente", headers=cab()).status_code == 404


def test_idempotencia_y_conflicto(cli, cab):
    headers = cab(clave="repetida")
    alta = cli.post(RUTA, json=CUERPO, headers=headers)
    repetida = cli.post(RUTA, json=dict(reversed(list(CUERPO.items()))), headers=headers)
    assert alta.status_code == repetida.status_code == 201
    assert alta.json() == repetida.json()
    assert repetida.headers["Idempotent-Replayed"] == "true"
    assert cli.post(RUTA, json=CUERPO | {"gravedad": 4}, headers=headers).status_code == 409
    otra = cli.post(RUTA, json=CUERPO, headers=cab("otro", clave="repetida"))
    assert otra.status_code == 201 and otra.json()["id"] != alta.json()["id"]


def test_replay_y_conflicto_con_escritor_activo(cli, cab, monkeypatch):
    headers = cab(clave="confirmada")
    original = cli.post(RUTA, json=CUERPO, headers=headers)
    assert original.status_code == 201
    conectar = db.conectar

    def sin_espera():
        conexion = conectar()
        conexion.execute("PRAGMA busy_timeout=1")
        return conexion

    monkeypatch.setattr(db, "conectar", sin_espera)
    with db.transaccion():
        replay = cli.post(RUTA, json=CUERPO, headers=headers)
        conflicto = cli.post(RUTA, json=CUERPO | {"gravedad": 4}, headers=headers)
        nueva = cli.post(RUTA, json=CUERPO, headers=cab("otro", clave="confirmada"))

    assert replay.status_code == 201 and replay.json() == original.json()
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert conflicto.status_code == 409
    assert nueva.status_code == 503
    recuperada = cli.post(RUTA, json=CUERPO, headers=cab("otro", clave="confirmada"))
    assert recuperada.status_code == 201 and recuperada.json()["id"] != original.json()["id"]
    with db.lectura() as c:
        for tabla in ("incidentes", "cola_incidentes", "idempotencia"):
            assert c.execute(f"SELECT count(*) FROM {tabla}").fetchone()[0] == 2


def test_replay_conserva_codigo_persistido(cli, cab, p08):
    from app.comun.idempotencia import ejecutar_idempotente

    # Simula una respuesta durable previa sin cambiar el código del endpoint.
    nuevo = p08.NuevoIncidente(**CUERPO)
    anterior = ejecutar_idempotente(
        "aceptada", "dueno-prueba", RUTA, nuevo.model_dump(),
        lambda c: p08.repositorio.crear_incidente(c, "dueno-prueba", nuevo).model_dump(mode="json"),
        codigo_ok=202,
    )
    replay = cli.post(RUTA, json=CUERPO, headers=cab(clave="aceptada"))
    assert replay.status_code == anterior.status_code == 202
    assert replay.content == anterior.body
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert cli.post(RUTA, json=CUERPO, headers=cab(clave="nueva")).status_code == 201


def test_idempotencia_concurrente(cli, cab):
    hilos = 8
    inicio = Barrier(hilos, timeout=5)
    headers = cab(clave="simultanea")

    def enviar(_):
        inicio.wait()
        return cli.post(RUTA, json=CUERPO, headers=headers)

    with ThreadPoolExecutor(hilos) as pool:
        respuestas = list(pool.map(enviar, range(hilos)))
    assert [r.status_code for r in respuestas] == [201] * hilos
    assert len({r.json()["id"] for r in respuestas}) == 1
    assert sum(r.headers.get("Idempotent-Replayed") == "true" for r in respuestas) == hilos - 1
    with db.lectura() as c:
        for tabla in ("incidentes", "cola_incidentes", "idempotencia"):
            assert c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] == 1


def _replica_proceso(ruta, headers, clave_publica, iniciar, canal):
    import app as paquete_app
    from app import config
    from app.comun import eventos, registro

    def sin_red(*args, **kwargs):
        raise AssertionError("Acceso saliente en réplica de prueba")

    config.DB_RUTA = ruta
    httpx.HTTPTransport.handle_request = sin_red
    paquete_app.dominio = import_module("app.src.11-Centro-de-emergencias-112.dominio")
    autenticacion = import_module(f"{paquete_app.dominio.__package__}.autenticacion")
    eventos.arrancar_envio = registro.configurar = lambda: None
    autenticacion._cache.update(
        claves={"p08-prueba": serialization.load_pem_public_key(clave_publica)},
        hasta=time.time() + 120,
    )
    from app.main import app

    with canal, TestClient(app) as cli:
        canal.send("lista")
        if not iniciar.wait(30):
            raise TimeoutError("La réplica no recibió la señal de inicio")
        respuesta = cli.post(RUTA, json=CUERPO, headers=headers)
        cola = paquete_app.dominio.cola
        limite = time.monotonic() + 5
        while True:
            try:
                reserva = cola.reservar(duracion_s=30)
                break
            except sqlite3.OperationalError as error:
                if not cola.es_contencion(error) or time.monotonic() >= limite:
                    raise
                time.sleep(0.01)
        canal.send({
            "codigo": respuesta.status_code,
            "id": respuesta.json()["id"],
            "replay": respuesta.headers.get("Idempotent-Replayed"),
            "reserva": reserva.incidente_id if reserva else None,
        })


def test_idempotencia_y_reserva_en_dos_replicas(base, cab, clave_rsa):
    contexto = get_context("spawn")
    iniciar = contexto.Event()
    headers = cab(clave="dos-replicas")
    clave_publica = clave_rsa.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    replicas = []
    try:
        for numero in (1, 2):
            receptor, emisor = contexto.Pipe(duplex=False)
            proceso = contexto.Process(
                name=f"replica-{numero}", target=_replica_proceso,
                args=(str(base), headers, clave_publica, iniciar, emisor),
            )
            replicas.append((proceso, receptor))
            with emisor:
                proceso.start()
        for proceso, receptor in replicas:
            assert receptor.poll(25), f"{proceso.name} no avisó de su arranque"
            assert receptor.recv() == "lista"
        iniciar.set()
        resultados = []
        for proceso, receptor in replicas:
            assert receptor.poll(25), f"{proceso.name} no envió el resultado"
            resultados.append(receptor.recv())
            proceso.join(timeout=10)
            assert proceso.exitcode == 0
    finally:
        for proceso, receptor in replicas:
            receptor.close()
            if proceso.is_alive():
                proceso.terminate()
                proceso.join(timeout=10)
            if not proceso.is_alive():
                proceso.close()

    assert [r["codigo"] for r in resultados] == [201, 201]
    assert len({r["id"] for r in resultados}) == 1
    assert sum(r["replay"] == "true" for r in resultados) == 1
    assert [r["reserva"] for r in resultados if r["reserva"]] == [resultados[0]["id"]]
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM incidentes").fetchone()[0] == 1
        assert c.execute("SELECT intentos FROM cola_incidentes").fetchone()[0] == 1


def test_429_no_acepta_el_alta_y_permite_reintentar_la_misma_clave(cli, cab, monkeypatch):
    ahora = time.time()
    monkeypatch.setattr(proteccion, "time", SimpleNamespace(time=lambda: ahora, perf_counter=time.perf_counter))
    monkeypatch.setattr(proteccion, "CUBETA", proteccion.Cubeta(1))
    for clave in ("primera", "segunda"):
        assert cli.post(RUTA, json=CUERPO, headers=cab(clave=clave)).status_code == 201
    headers = cab(clave="en-espera")
    respuesta = cli.post(RUTA, json=CUERPO, headers=headers)
    assert respuesta.status_code == 429
    assert int(respuesta.headers["Retry-After"]) > 0
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM incidentes").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM idempotencia WHERE clave = 'en-espera'").fetchone()[0] == 0
    ahora += 1
    aceptada = cli.post(RUTA, json=CUERPO, headers=headers)
    assert aceptada.status_code == 201
    assert aceptada.headers.get("Idempotent-Replayed") is None


def test_base_ocupada_devuelve_503_y_permite_reintentar(cli, cab, monkeypatch):
    conectar = db.conectar

    def conexion_con_espera_corta():
        c = conectar()
        c.execute("PRAGMA busy_timeout=1")
        return c

    monkeypatch.setattr(db, "conectar", conexion_con_espera_corta)
    headers = cab(clave="ocupada")
    with db.transaccion():
        respuesta = cli.post(RUTA, json=CUERPO, headers=headers)
    assert respuesta.status_code == 503
    assert int(respuesta.headers["Retry-After"]) > 0
    assert cli.post(RUTA, json=CUERPO, headers=headers).status_code == 201


def test_rollback_del_alta_y_reintento(cli, cab):
    with db.transaccion() as c:
        c.execute("""CREATE TRIGGER fallo_idempotencia BEFORE INSERT ON idempotencia
                     BEGIN SELECT RAISE(ABORT, 'fallo simulado'); END""")
    headers = cab(clave="rollback")
    assert cli.post(RUTA, json=CUERPO, headers=headers).status_code == 500
    with db.transaccion() as c:
        for tabla in ("incidentes", "cola_incidentes", "idempotencia"):
            assert c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] == 0
        c.execute("DROP TRIGGER fallo_idempotencia")
    assert cli.post(RUTA, json=CUERPO, headers=headers).status_code == 201


def test_auditoria_clasifica_los_cuatro_estados(cli, cab, p08, nuevo, reloj):
    ruta = "/v1/auditoria"
    inspector = cab("inspector-prueba", "inspector")
    assert cli.get(ruta, headers=cab()).status_code == 403
    contadores = {"recibidos": 0, "asignados": 0, "pendientes": 0, "cerrados": 0}
    assert contadores.items() <= cli.get(ruta, headers=inspector).json().items()

    pendiente = nuevo(5)
    asignado = nuevo(4)
    en_camino = nuevo(3)
    cerrado = nuevo(2)
    with db.transaccion() as c:
        c.executemany("UPDATE incidentes SET estado = ? WHERE id = ?", [
            ("asignado", asignado), ("en_camino", en_camino), ("cerrado", cerrado),
        ])
    reserva = p08.cola.reservar(duracion_s=10)
    assert reserva.incidente_id == pendiente
    reloj.ahora += 3
    assert p08.cola.escalar_criticos() == [pendiente]
    assert p08.cola.reprogramar(reserva, demora_s=5)

    contadores = {"recibidos": 4, "asignados": 2, "pendientes": 1, "cerrados": 1}
    assert contadores.items() <= cli.get(ruta, headers=inspector).json().items()
