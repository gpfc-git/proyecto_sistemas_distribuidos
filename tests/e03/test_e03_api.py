"""E03 · API: POST/GET /v1/pagos, reembolso, auditoría, analítica. RESPONSABLE: Gonzalo.

Cada test es una especificación: quitar su skip en el mismo PR que lo implementa.
Ayudas: cab(sub, rol, **headers) de tests/conftest.py y crear_cliente() de pruebas/apoyo.py.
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
    """Rol servicio + Idempotency-Key -> 201 {id, estado: 'pendiente'}."""


@TODO
def test_crear_pago_misma_clave_mismo_pago(cli):
    """Misma clave + mismo cuerpo -> mismo id, sin segunda fila. Misma clave + otro cuerpo -> 409. Sin clave -> 400."""


@TODO
def test_crear_pago_validacion_400(cli):
    """Importe negativo, > 100_000_000, campo que falta, campo de más, JSON roto -> 400."""


@TODO
def test_crear_pago_solo_rol_servicio(cli):
    """Ciudadano -> 403. Sin token / caducado -> 401."""


@TODO
def test_leer_pago_creador_e_inspector(cli):
    """Creador e inspector -> 200; otro servicio -> 403; id desconocido -> 404. Sin columnas internas."""


@TODO
def test_reembolso_solo_completado(cli):
    """pendiente/rechazado -> 409. completado -> 201 y paso pasa a reembolso_cargo. Repetido -> misma respuesta."""


@TODO
def test_reembolso_solo_creador(cli):
    """Otro servicio -> 403."""


@TODO
def test_auditoria_campos_de_la_ficha(cli):
    """El inspector recibe completados, rechazados, importe_completado_cent, pendientes (números reales)."""


@TODO
def test_analitica_por_dia(cli):
    """Solo inspector. Agrupa por día y estado."""
