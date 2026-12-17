"""Altas: liberar una cama una sola vez y conservar la historia."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.comun import db, eventos
from tests.conftest import cab
from tests.test_e08_crear_ingreso import E08, hospital, ingresar


def alta(client, ingreso_id, clave="alta-0", cuerpo=None, rol="profesional"):
    headers = cab("medico", rol)
    if clave is not None:
        headers["Idempotency-Key"] = clave
    return client.post(f"/v1/ingresos/{ingreso_id}/alta",
                       json={} if cuerpo is None else cuerpo, headers=headers)


def test_alta_libera_cama_conserva_historia_y_publica(hospital):
    ingreso = ingresar(hospital).json()
    r = alta(hospital, ingreso["id"])
    assert r.status_code == 201
    assert r.json()["estado"] == "alta" and r.json()["alta"]
    with db.lectura() as c:
        assert c.execute("SELECT paciente FROM camas WHERE id_cama=?", (ingreso["id_cama"],)).fetchone()[0] is None
        historia = E08.ingresos.de_paciente(c, "p0")
        assert len(historia) == 1 and historia[0]["estado"] == "alta"
        assert E08.ingresos.auditoria(c) == {
            "camas_totales": 4, "camas_ocupadas": 0, "ingresos": 1, "altas": 1}
        filas = c.execute("SELECT destino, cuerpo FROM outbox WHERE tipo='alta.medica'").fetchall()
        assert len(filas) == 1 and filas[0]["destino"] == "aseguradora"
        assert json.loads(filas[0]["cuerpo"])["datos"] == {
            "poliza": "poliza-0", "ingreso": ingreso["id"], "importe_cent": 50000,
            "iban_hospital": None}


def test_alta_repetida_no_libera_la_cama_reutilizada(hospital):
    id = ingresar(hospital).json()["id"]
    primera = alta(hospital, id)
    nuevo = ingresar(hospital, "p1", "ingreso-1")
    assert nuevo.status_code == 201
    repetida = alta(hospital, id)
    otra_clave = alta(hospital, id, "alta-otra")
    assert repetida.json() == primera.json() == otra_clave.json()
    assert repetida.headers["Idempotent-Replayed"] == "true"
    assert alta(hospital, id, cuerpo={"nota": "otro cuerpo"}).status_code == 409
    with db.lectura() as c:
        assert c.execute("SELECT paciente FROM camas WHERE id_cama='101'").fetchone()[0] == "p1"
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE tipo='alta.medica'").fetchone()[0] == 1


def test_paciente_puede_reingresar_tras_alta(hospital):
    primero = ingresar(hospital).json()["id"]
    assert alta(hospital, primero).status_code == 201
    segundo = ingresar(hospital, clave="reingreso")
    assert segundo.status_code == 201 and segundo.json()["id"] != primero
    with db.lectura() as c:
        assert len(E08.ingresos.de_paciente(c, "p0")) == 2


def test_altas_concurrentes_publican_un_solo_evento(hospital):
    id = ingresar(hospital).json()["id"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        respuestas = list(pool.map(lambda i: alta(hospital, id, f"alta-{i}"), range(8)))
    assert all(r.status_code == 201 for r in respuestas)
    assert all(r.json() == respuestas[0].json() for r in respuestas)
    with db.lectura() as c:
        assert E08.ingresos.auditoria(c)["altas"] == 1
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE tipo='alta.medica'").fetchone()[0] == 1


@pytest.mark.parametrize("rol", ["ciudadano", "servicio", "inspector"])
def test_alta_exige_profesional(hospital, rol):
    id = ingresar(hospital).json()["id"]
    assert alta(hospital, id, rol=rol).status_code == 403


def test_alta_valida_clave_cuerpo_y_existencia(hospital):
    id = ingresar(hospital).json()["id"]
    assert alta(hospital, id, clave=None).status_code == 400
    assert alta(hospital, id, clave=" ").status_code == 400
    assert alta(hospital, id, clave="x" * 101).status_code == 400
    assert alta(hospital, "no-existe").status_code == 404
    ruta = f"/v1/ingresos/{id}/alta"
    headers = cab("medico", "profesional", **{"Idempotency-Key": "validar"})
    assert hospital.post(ruta, headers=headers).status_code == 400
    assert hospital.post(ruta, headers=headers, json=[]).status_code == 400
    assert hospital.post(ruta, json={}).status_code == 401


def test_fallo_evento_revierte_alta_y_liberacion(hospital, monkeypatch):
    id = ingresar(hospital).json()["id"]
    original = eventos.publicar
    def fallo(*a, **k):
        raise RuntimeError("fallo simulado al guardar el alta")
    monkeypatch.setattr(eventos, "publicar", fallo)
    assert alta(hospital, id).status_code == 500
    with db.lectura() as c:
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 1
        assert c.execute("SELECT estado FROM ingresos WHERE id=?", (id,)).fetchone()[0] == "activo"
        assert c.execute("SELECT COUNT(*) FROM idempotencia WHERE clave='alta-0'").fetchone()[0] == 0
    monkeypatch.setattr(eventos, "publicar", original)
    assert alta(hospital, id).status_code == 201


def test_inconsistencia_no_libera_cama_ajena(hospital):
    id = ingresar(hospital).json()["id"]
    with db.transaccion() as c:
        c.execute("UPDATE camas SET paciente='p1' WHERE id_cama='101'")
    assert alta(hospital, id).status_code == 500
    with db.lectura() as c:
        assert c.execute("SELECT paciente FROM camas WHERE id_cama='101'").fetchone()[0] == "p1"
        assert c.execute("SELECT estado FROM ingresos WHERE id=?", (id,)).fetchone()[0] == "activo"
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE tipo='alta.medica'").fetchone()[0] == 0


def test_alta_iban_configurado(hospital, monkeypatch):
    monkeypatch.setenv("IBAN_HOSPITAL", " ES00PRUEBA123 ")
    ingreso = ingresar(hospital).json()["id"]
    assert alta(hospital, ingreso).status_code == 201
    monkeypatch.setenv("IBAN_HOSPITAL", "ES00OTRA456")
    assert alta(hospital, ingreso, "otra-clave").status_code == 201
    with db.lectura() as c:
        filas = c.execute("SELECT cuerpo FROM outbox WHERE tipo='alta.medica'").fetchall()
    assert len(filas) == 1
    assert json.loads(filas[0]["cuerpo"])["datos"]["iban_hospital"] == "ES00PRUEBA123"


def test_iban_largo_no_confirma_alta(hospital, monkeypatch):
    ingreso = ingresar(hospital).json()["id"]
    monkeypatch.setenv("IBAN_HOSPITAL", "X" * 35)
    assert alta(hospital, ingreso).status_code == 503
    with db.lectura() as c:
        assert c.execute("SELECT estado FROM ingresos WHERE id=?", (ingreso,)).fetchone()[0] == "activo"
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE tipo='alta.medica'").fetchone()[0] == 0
    monkeypatch.setenv("IBAN_HOSPITAL", "ES00PRUEBA123")
    assert alta(hospital, ingreso).status_code == 201
