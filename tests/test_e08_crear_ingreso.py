"""Ingresos HTTP con SQLite real y dependencias simuladas."""
import json
import importlib
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app import config
from app.comun import cliente, db, eventos
from tests.conftest import cab
from tests.test_e08_esqueleto import cargar_e08

E08 = cargar_e08()


@pytest.fixture
def hospital(tmp_path, monkeypatch):
    notificar = importlib.import_module(E08.__package__ + ".notificar")
    monkeypatch.setattr(notificar, "_en_segundo_plano", lambda *args: None)
    monkeypatch.delenv("IBAN_HOSPITAL", raising=False)
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "hospital.db"))
    monkeypatch.setattr(eventos, "_enviar_pendientes", lambda: None)
    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(200, json={"cubierto": True}))
    db.crear_esquema(E08.ESQUEMA)
    with db.transaccion() as c:
        c.executemany("INSERT INTO pacientes (id, nombre, poliza) VALUES (?, ?, ?)",
                      [(f"p{i}", "Paciente de prueba", f"poliza-{i}") for i in range(12)])
    app = FastAPI()
    app.include_router(E08.router)

    @app.exception_handler(HTTPException)
    async def error_http(request, exc):
        return JSONResponse(exc.detail, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def error_entrada(request, exc):
        return JSONResponse({"error": "entrada_no_valida"}, status_code=400)

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def ingresar(client, paciente="p0", clave="ingreso-0", rol="profesional", motivo="Prueba"):
    headers = cab("medico", rol)
    if clave is not None:
        headers["Idempotency-Key"] = clave
    return client.post("/v1/ingresos", json={"paciente": paciente, "motivo": motivo}, headers=headers)


def test_ingreso_guarda_cama_historial_evento_y_clave(hospital):
    r = ingresar(hospital)
    assert r.status_code == 201
    d = r.json()
    assert d["id_cama"] == "101" and d["cobertura"] == "cubierto"
    with db.lectura() as c:
        assert c.execute("SELECT paciente FROM camas WHERE id_cama='101'").fetchone()[0] == "p0"
        assert E08.ingresos.de_paciente(c, "p0")[0]["id"] == d["id"]
        assert E08.ingresos.auditoria(c) == {
            "camas_totales": 4, "camas_ocupadas": 1, "ingresos": 1, "altas": 0}
        evento = c.execute("SELECT destino, cuerpo FROM outbox").fetchone()
        assert evento["destino"] == "aseguradora"
        cuerpo = json.loads(evento["cuerpo"])
        assert cuerpo["tipo"] == "ingreso.creado"
        assert cuerpo["datos"]["ingreso"] == d["id"]
        assert cuerpo["datos"]["poliza"] == "poliza-0"
        assert cuerpo["datos"]["paciente"] == "p0"


def test_repeticion_devuelve_mismo_ingreso_incluso_si_cae_aseguradora(hospital, monkeypatch):
    primero = ingresar(hospital)
    def caida(*a, **k):
        raise httpx.ConnectError("dependencia de prueba caída")
    monkeypatch.setattr(cliente, "llamar", caida)
    repetido = ingresar(hospital)
    assert repetido.status_code == 201
    assert repetido.json() == primero.json()
    assert repetido.headers["Idempotent-Replayed"] == "true"
    assert ingresar(hospital, motivo="Otro motivo").status_code == 409
    assert ingresar(hospital, clave="otra-clave").status_code == 409
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM ingresos").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


@pytest.mark.parametrize("clave", [None, "", " ", "a" * 101])
def test_exige_clave_valida(hospital, clave):
    assert ingresar(hospital, clave=clave).status_code == 400
    with db.lectura() as c:
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 0


@pytest.mark.parametrize("rol", ["ciudadano", "servicio", "inspector"])
def test_solo_profesional_ingresa(hospital, rol):
    assert ingresar(hospital, rol=rol).status_code == 403


def test_sin_token_y_paciente_inexistente(hospital):
    assert hospital.post("/v1/ingresos", json={"paciente": "p0", "motivo": "Prueba"}).status_code == 401
    assert ingresar(hospital, paciente="no-existe").status_code == 404


@pytest.mark.parametrize("datos", [
    {}, {"paciente": "p0"}, {"paciente": "", "motivo": "Prueba"},
    {"paciente": "p0", "motivo": ""}, {"paciente": "p0", "motivo": "a" * 201},
    {"paciente": "p0", "motivo": "Prueba", "id_cama": "101"},
])
def test_valida_cuerpo(hospital, datos):
    r = hospital.post("/v1/ingresos", json=datos, headers=cab("medico", "profesional", **{"Idempotency-Key": "validacion"}))
    assert r.status_code == 400


@pytest.mark.parametrize("respuesta,esperado", [
    (httpx.Response(200, json={"cubierto": False}), 403),
    (httpx.Response(404, json={}), 403),
    (httpx.Response(503, json={}), 201),
    (httpx.Response(200, json={"cubierto": "false"}), 201),
    (httpx.Response(200, content=b"no-json"), 201),
])
def test_cobertura_y_respuesta_invalida(hospital, monkeypatch, respuesta, esperado):
    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: respuesta)
    r = ingresar(hospital)
    assert r.status_code == esperado
    if esperado == 201:
        assert r.json()["cobertura"] == "pendiente"
    else:
        with db.lectura() as c:
            assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 0


def test_llamada_aseguradora_fuera_de_la_transaccion(hospital, monkeypatch):
    def cobertura(servicio, metodo, ruta, **kwargs):
        assert (servicio, metodo, ruta) == ("aseguradora", "GET", "/v1/polizas/poliza-0/cobertura?acto=ingreso")
        with db.transaccion() as c:
            c.execute("SELECT 1")
        return httpx.Response(200, json={"cubierto": True})
    monkeypatch.setattr(cliente, "llamar", cobertura)
    assert ingresar(hospital).status_code == 201


def test_fallo_del_evento_revierte_todo(hospital, monkeypatch):
    original = eventos.publicar
    def fallo(*a, **k):
        raise RuntimeError("fallo simulado al guardar el evento")
    monkeypatch.setattr(eventos, "publicar", fallo)
    assert ingresar(hospital).status_code == 500
    with db.lectura() as c:
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 0
        assert c.execute("SELECT COUNT(*) FROM ingresos").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM idempotencia").fetchone()[0] == 0
    monkeypatch.setattr(eventos, "publicar", original)
    assert ingresar(hospital).status_code == 201


def test_concurrencia_doce_pacientes_cuatro_camas(hospital):
    with ThreadPoolExecutor(max_workers=12) as pool:
        respuestas = list(pool.map(lambda i: ingresar(hospital, f"p{i}", f"clave-{i}"), range(12)))
    assert [r.status_code for r in respuestas].count(201) == 4
    assert [r.status_code for r in respuestas].count(409) == 8
    asignadas = [r.json()["id_cama"] for r in respuestas if r.status_code == 201]
    assert len(set(asignadas)) == 4
    with db.lectura() as c:
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 4
        assert c.execute("SELECT COUNT(*) FROM ingresos").fetchone()[0] == 4
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 4


def test_concurrencia_misma_clave_crea_un_solo_ingreso(hospital):
    with ThreadPoolExecutor(max_workers=8) as pool:
        respuestas = list(pool.map(lambda _: ingresar(hospital), range(8)))
    assert all(r.status_code == 201 for r in respuestas)
    assert len({r.json()["id"] for r in respuestas}) == 1
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1
