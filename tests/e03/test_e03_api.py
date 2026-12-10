"""E03 · API: POST/GET /v1/pagos, refund, audit, analytics. OWNER: Gonzalo.

Each test is a spec: remove its skip in the same PR that implements it.
Helpers: cab(sub, rol, **headers) from tests/conftest.py and crear_cliente() from pruebas/apoyo.py.
"""
import importlib

import pytest

from tests.conftest import cab  # noqa: F401

apoyo = importlib.import_module("app.src.03-Pasarela-de-pagos.pruebas.apoyo")
TODO = pytest.mark.skip(reason="TODO Gonzalo")

PAGO = {"pagador_iban": "ES-ANA", "cobrador_iban": "ES-HACIENDA", "importe_cent": 1500, "concepto": "IRPF 2026"}


@pytest.fixture(scope="module")
def cli():
    with apoyo.crear_cliente() as c:
        yield c


@TODO
def test_crear_pago_201_pendiente(cli):
    """Service role + Idempotency-Key -> 201 {id, estado: 'pendiente'}."""


@TODO
def test_crear_pago_misma_clave_mismo_pago(cli):
    """Same key + same body -> same id, no second row. Same key + other body -> 409. No key -> 400."""


@TODO
def test_crear_pago_validacion_400(cli):
    """Negative amount, > 100_000_000, missing field, extra field, broken JSON -> 400."""


@TODO
def test_crear_pago_solo_rol_servicio(cli):
    """Citizen -> 403. No token / expired -> 401."""


@TODO
def test_leer_pago_creador_e_inspector(cli):
    """Creator and inspector -> 200; another service -> 403; unknown id -> 404. No internal columns."""


@TODO
def test_reembolso_solo_completado(cli):
    """pendiente/rechazado -> 409. completado -> 201 and paso becomes reembolso_cargo. Repeated -> same answer."""


@TODO
def test_reembolso_solo_creador(cli):
    """Another service -> 403."""


@TODO
def test_auditoria_campos_de_la_ficha(cli):
    """Inspector gets completados, rechazados, importe_completado_cent, pendientes (real numbers)."""


@TODO
def test_analitica_por_dia(cli):
    """Inspector only. Groups by day and estado."""
