# hito r5: prueba de caos propia. pagos se cae a mitad del pico y luego vuelve
import pytest

from app.comun import cliente
from tests.conftest import cab
from tests.test_e07_cola_cobro import (PagosFalso, alerta, auditoria, cobro, dominio_e07,  # noqa: F401
                                       leer, presentar, reintentar_ya, vaciar_cola)

CARGA = 40


@pytest.fixture
def pagos(monkeypatch):
    falso = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", falso)
    monkeypatch.setattr(cobro, "HACIENDA_IBAN", "ES99HACIENDA")
    # la alerta salta justo cuando se atascan los cobros de la segunda mitad
    monkeypatch.setattr(alerta, "UMBRAL", alerta.cobros_atascados() + CARGA // 2)
    monkeypatch.setattr(alerta, "activa", False)
    return falso


def test_pagos_cae_a_mitad_de_carga_y_no_se_pierde_ningun_cobro(cli, pagos):
    antes = auditoria(cli)

    primera = [presentar(cli, sub=f"caos{i}").json()["id"] for i in range(CARGA // 2)]
    vaciar_cola()

    pagos.caido = True
    respuestas = [presentar(cli, sub=f"caos{i}") for i in range(CARGA // 2, CARGA)]
    # con pagos caído hacienda sigue aceptando declaraciones
    assert all(r.status_code == 202 for r in respuestas)
    segunda = [r.json()["id"] for r in respuestas]
    for _ in range(alerta.INTENTOS):
        for id_ in segunda:
            reintentar_ya(id_)
        vaciar_cola()

    durante = auditoria(cli)
    assert durante["declaraciones"] - antes["declaraciones"] == CARGA
    assert durante["en_cola"] == 0
    assert all(leer(id_)["estado"] == "resuelta" for id_ in primera + segunda)
    assert all(leer(id_)["cobro_estado"] == "pendiente" for id_ in segunda)
    assert cli.get("/v1/alertas", headers=cab("prof", "inspector")).json()["activa"] is True

    pagos.caido = False
    for id_ in segunda:
        reintentar_ya(id_)
    vaciar_cola()

    despues = auditoria(cli)
    assert despues["cobros_completados"] - antes["cobros_completados"] == CARGA
    for id_ in primera + segunda:
        assert leer(id_)["cobro_estado"] == "completado"
        assert pagos.llamadas[cobro.clave_pago(id_)] == 1
    assert cli.get("/v1/alertas", headers=cab("prof", "inspector")).json()["activa"] is False


def test_si_pagos_no_vuelve_los_cobros_siguen_pendientes(cli, pagos):
    pagos.caido = True
    ids = [presentar(cli, sub=f"caido{i}").json()["id"] for i in range(5)]
    for _ in range(alerta.INTENTOS + 2):
        for id_ in ids:
            reintentar_ya(id_)
        vaciar_cola()
    for id_ in ids:
        declaracion = leer(id_)
        # ni se da por cobrado ni se rechaza: espera a que pagos vuelva
        assert declaracion["cobro_estado"] == "pendiente"
        assert declaracion["cobro_intentos"] == alerta.INTENTOS + 2
    assert pagos.cobros == {}
