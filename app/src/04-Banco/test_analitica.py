"""Analítica del Banco (S12): se calcula con el libro de movimientos y detecta un saldo que no cuadra."""
import uuid
from importlib import import_module

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.comun import db
from tests.conftest import cab

dominio = import_module("app.src.04-Banco.dominio")
INSPECTOR = cab("prof", "inspector")


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "banco.db"))
    db.crear_esquema(dominio.ESQUEMA)
    app = FastAPI()
    app.include_router(dominio.router)
    return TestClient(app)


def post(cliente, ruta, sub, rol, cuerpo):
    r = cliente.post(ruta, json=cuerpo, headers=cab(sub, rol, **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def cuentas(cliente):
    """Ana recibe 1000 y 500, pasa 300 a Luis y paga 200, que cobra Luis."""
    ana, luis = (post(cliente, "/v1/cuentas", "servicio-registro", "servicio", {"titular": t})["iban"] for t in ("ana", "luis"))
    for importe in (1000, 500):
        post(cliente, "/v1/depositos", "servicio-registro", "servicio", {"iban": ana, "importe_cent": importe})
    post(cliente, "/v1/transferencias", "ana", "ciudadano", {"origen": ana, "destino": luis, "importe_cent": 300})
    post(cliente, "/v1/cargos", "servicio-pagos", "servicio", {"iban": ana, "importe_cent": 200, "pago": "p1"})
    post(cliente, "/v1/abonos", "servicio-pagos", "servicio", {"iban": luis, "importe_cent": 200, "pago": "p1"})
    return ana, luis


def test_resumen_de_los_movimientos(cliente, cuentas):
    ana, luis = cuentas
    r = cliente.get("/v1/analitica", headers=INSPECTOR).json()
    assert {f["tipo"]: (f["movimientos"], f["importe_cent"], f["importe_medio_cent"]) for f in r["por_tipo"]} == {
        "deposito": (2, 1500, 750), "transferencia": (1, 300, 300), "cargo": (1, 200, 200), "abono": (1, 200, 200)}
    assert sum(f["movimientos"] for f in r["por_hora"]) == 5
    assert r["cuentas_mas_activas"] == [{"iban": ana, "movimientos": 4, "importe_cent": 2000},
                                        {"iban": luis, "movimientos": 2, "importe_cent": 500}]
    assert r["cuadra"] is True and r["cuentas_descuadradas"] == []


def test_detecta_un_saldo_que_no_sale_de_los_movimientos(cliente, cuentas):
    _, luis = cuentas
    with db.transaccion() as c:
        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + 1 WHERE iban = ?", (luis,))
    r = cliente.get("/v1/analitica", headers=INSPECTOR).json()
    assert r["cuadra"] is False
    assert r["cuentas_descuadradas"] == [{"iban": luis, "saldo_cent": 501, "segun_movimientos_cent": 500}]


def test_sin_movimientos(cliente):
    assert cliente.get("/v1/analitica", headers=INSPECTOR).json() == {
        "por_tipo": [], "por_hora": [], "cuentas_mas_activas": [], "cuadra": True, "cuentas_descuadradas": []}


def test_solo_el_inspector(cliente):
    assert cliente.get("/v1/analitica").status_code == 401
    assert cliente.get("/v1/analitica", headers=cab("servicio-pagos", "servicio")).status_code == 403
