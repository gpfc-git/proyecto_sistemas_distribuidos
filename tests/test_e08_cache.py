"""Dos pruebas de la caché: reutilizar lecturas y detectar cambios."""
from app.comun import db
from tests.conftest import cab
from tests.test_e08_crear_ingreso import hospital


def test_reutiliza_el_conteo(hospital, monkeypatch):
    consultas = []
    conectar_original = db.conectar

    def conectar():
        c = conectar_original()
        c.set_trace_callback(consultas.append)
        return c

    monkeypatch.setattr(db, "conectar", conectar)
    headers = cab("sonda", "inspector")
    primera = hospital.get("/v1/camas", headers=headers)
    segunda = hospital.get("/v1/camas", headers=headers)
    assert primera.json() == segunda.json() == {"libres_por_planta": {"1": 2, "2": 2}}
    conteos = [sql for sql in consultas if "SUM(paciente IS NULL)" in sql]
    assert len(conteos) == 1


def test_detecta_cambios_de_otra_conexion(hospital):
    headers = cab("sonda", "inspector")
    assert hospital.get("/v1/camas", headers=headers).json()["libres_por_planta"]["1"] == 2
    with db.transaccion() as c:
        c.execute("UPDATE camas SET paciente='p0' WHERE id_cama='101'")
    assert hospital.get("/v1/camas", headers=headers).json()["libres_por_planta"]["1"] == 1
    with db.transaccion() as c:
        c.execute("UPDATE camas SET paciente=NULL WHERE id_cama='101'")
    assert hospital.get("/v1/camas", headers=headers).json()["libres_por_planta"]["1"] == 2
