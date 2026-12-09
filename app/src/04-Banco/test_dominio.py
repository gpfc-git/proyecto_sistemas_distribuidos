import uuid
from importlib import import_module

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.comun import db
from tests.conftest import cab

dominio = import_module("app.src.04-Banco.dominio")


@pytest.fixture(scope="module")
def cliente():
    db.crear_esquema(dominio.ESQUEMA)
    app = FastAPI()
    app.include_router(dominio.router)
    return TestClient(app)


def test_rutas_del_banco_declaradas():
    app = FastAPI()
    app.include_router(dominio.router)
    rutas = app.openapi()["paths"]
    assert "get" in rutas["/v1/cuentas/{iban}"]
    for ruta in ("cuentas", "depositos", "transferencias", "cargos", "abonos"):
        assert "post" in rutas[f"/v1/{ruta}"]


def test_prueba_alta(cliente):
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "carlos"},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 201
    assert r.json()["iban"].startswith("ES00BANC")

def test_persistencia_saldo_cero(cliente):
    
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "carlos"},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 201
    iban = r.json()["iban"]

  
    g = cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano"))
    assert g.status_code == 200
    assert g.json()["iban"] == iban
    assert g.json()["saldo_cent"] == 0

def test_alta_ciudadano_prohibido(cliente):
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "ana"},
        headers=cab("ana", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 403

def test_consulta_permisos(cliente):
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "carlos"},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    iban = r.json()["iban"]

    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano")).status_code == 200
    
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("prof", "inspector")).status_code == 200

    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("luis", "ciudadano")).status_code == 403

    assert cliente.get("/v1/cuentas/ES00BANCNOEXISTE", headers=cab("prof", "inspector")).status_code == 404   

def test_claves_repetidas(cliente):
    clave = uuid.uuid4().hex
    cabeceras = cab("servicio-registro", "servicio", **{"Idempotency-Key": clave})

    r1 = cliente.post("/v1/cuentas", json={"titular": "carlos"}, headers=cabeceras)
    r2 = cliente.post("/v1/cuentas", json={"titular": "carlos"}, headers=cabeceras)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["iban"] == r2.json()["iban"]
    assert r2.headers.get("Idempotent-Replayed") == "true"

    r3 = cliente.post("/v1/cuentas", json={"titular": "felipe"}, headers=cabeceras)
    assert r3.status_code == 409


    r4 = cliente.post("/v1/cuentas", json={"titular": "carlos"},
                      headers=cab("servicio-registro", "servicio"))
    assert r4.status_code == 400
