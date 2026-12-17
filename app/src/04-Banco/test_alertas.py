"""Alertas del Banco (R4): saltan cuando el dinero no cuadra o el outbox se atasca, y avisan una sola vez."""
import logging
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
    monkeypatch.setattr(dominio, "_alertas_activas", {})
    db.crear_esquema(dominio.ESQUEMA)
    app = FastAPI()
    app.include_router(dominio.router)
    return TestClient(app)


def cuenta_con_saldo(cliente, importe):
    iban = cliente.post("/v1/cuentas", json={"titular": "ana"},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})).json()["iban"]
    cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": importe},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}))
    return iban


def reglas(cliente):
    r = cliente.get("/v1/alertas", headers=INSPECTOR)
    assert r.status_code == 200
    return {a["regla"] for a in r.json()["alertas"]}


def test_sin_problemas_no_hay_alertas(cliente):
    cuenta_con_saldo(cliente, 1000)
    assert reglas(cliente) == set()


def test_salta_si_el_dinero_no_cuadra(cliente):
    iban = cuenta_con_saldo(cliente, 1000)
    with db.transaccion() as c:                    # dinero que aparece sin depósito
        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + 1 WHERE iban = ?", (iban,))
    assert reglas(cliente) == {"dinero_descuadrado"}


def test_salta_si_el_outbox_se_atasca(cliente, monkeypatch):
    monkeypatch.setattr(dominio, "OUTBOX_MAX_PENDIENTES", 3)
    for _ in range(4):                             # 4 depósitos = 4 eventos sin entregar (Hacienda caída)
        cuenta_con_saldo(cliente, 10)
    with db.lectura() as c:
        pendientes = c.execute("SELECT COUNT(*) FROM outbox WHERE enviado = 0").fetchone()[0]
    assert pendientes > 3
    assert "outbox_atascado" in reglas(cliente)


def test_solo_las_ve_el_inspector(cliente):
    assert cliente.get("/v1/alertas", headers=cab("ana", "ciudadano")).status_code == 403


def test_avisa_al_empezar_y_al_resolverse_sin_repetir(cliente, caplog):
    iban = cuenta_con_saldo(cliente, 1000)
    caplog.set_level(logging.WARNING, logger="alertas")
    with db.transaccion() as c:
        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + 1 WHERE iban = ?", (iban,))

    dominio.comprobar_alertas()
    dominio.comprobar_alertas()                    # sigue igual: no se repite
    alertas = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(alertas) == 1 and "ALERTA dinero_descuadrado" in alertas[0].getMessage()

    with db.transaccion() as c:                    # se arregla
        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent - 1 WHERE iban = ?", (iban,))
    dominio.comprobar_alertas()
    assert any("alerta resuelta: dinero_descuadrado" in r.getMessage() for r in caplog.records)