import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter

from app.comun import db
from tests.test_e11_fixtures import (  # noqa: F401
    aplicacion, base, cab, clave_rsa, cli, nuevo, p08, red_bloqueada, reloj,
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


def test_idempotencia_y_reserva_en_dos_replicas(base, cab, clave_rsa, tmp_path):
    programa = """
import importlib
import json
import socket
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi.testclient import TestClient

import app
from app.comun import auth, eventos, registro

def sin_red(*args, **kwargs):
    raise AssertionError('Acceso saliente en replica de prueba')

socket.socket.connect = socket.socket.connect_ex = sin_red
app.dominio = importlib.import_module('app.src.11-Centro-de-emergencias-112.dominio')
eventos.arrancar_envio = registro.configurar = lambda: None
from app.main import app as aplicacion

nombre = sys.argv[1]
datos = json.load(sys.stdin)
auth._cache.update(claves={'p08-prueba': load_pem_public_key(datos['clave_publica'].encode())},
                   hasta=time.time() + 60)
with TestClient(aplicacion) as cli:
    barrera = Path(datos['barrera'])
    (barrera / nombre).touch()
    limite = time.monotonic() + 10
    while len(list(barrera.iterdir())) < 2:
        if time.monotonic() >= limite:
            raise RuntimeError('No llegó la otra réplica')
        time.sleep(0.01)
    r = cli.post('/v1/incidentes', json=datos['cuerpo'], headers=datos['headers'])
    reserva = app.dominio.cola.reservar(duracion_s=30)
    print(json.dumps({'codigo': r.status_code, 'id': r.json()['id'],
                      'replay': r.headers.get('Idempotent-Replayed'),
                      'reserva': reserva.incidente_id if reserva else None}))
"""
    barrera = tmp_path / "barrera"
    barrera.mkdir()
    datos = json.dumps({
        "barrera": str(barrera), "cuerpo": CUERPO, "headers": cab(clave="dos-replicas"),
        "clave_publica": clave_rsa.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode(),
    })

    def replica(nombre):
        resultado = subprocess.run(
            [sys.executable, "-B", "-c", programa, nombre], input=datos, text=True, capture_output=True,
            env=os.environ | {"DB_RUTA": str(base)}, cwd=Path(__file__).resolve().parents[1], timeout=20,
        )
        assert resultado.returncode == 0, resultado.stderr
        return json.loads(resultado.stdout)

    with ThreadPoolExecutor(2) as pool:
        resultados = list(pool.map(replica, ["uno", "dos"]))
    assert [r["codigo"] for r in resultados] == [201, 201]
    assert len({r["id"] for r in resultados}) == 1
    assert sum(r["replay"] == "true" for r in resultados) == 1
    assert [r["reserva"] for r in resultados if r["reserva"]] == [resultados[0]["id"]]
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM incidentes").fetchone()[0] == 1
        assert c.execute("SELECT intentos FROM cola_incidentes").fetchone()[0] == 1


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
