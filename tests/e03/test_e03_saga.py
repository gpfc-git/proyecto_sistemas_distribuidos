"""E03 · Saga: state machine, Banco calls, leases, events. OWNER: Pablo.

Each test is a spec: remove its skip in the same PR that implements it.
Pattern: insert a payment straight into the table, swap cliente.llamar for BancoFalso,
call motor.avanzar() by hand (no thread), assert on the row and on falso.llamadas / falso.total().
"""
import importlib

import pytest

PAQUETE = "app.src.03-Pasarela-de-pagos"
motor = importlib.import_module(f"{PAQUETE}.saga.motor")
falsos = importlib.import_module(f"{PAQUETE}.pruebas.falsos")
TODO = pytest.mark.skip(reason="TODO Pablo")


@TODO
def test_banco_traduce_respuestas():
    """banco.cargar/abonar: 201 -> HECHO, 409 -> SIN_SALDO, 404 -> NO_EXISTE,
    timeout / 5xx / 429 / CircuitoAbierto -> DUDA. Always sends clave_banco(pago_id, paso)."""


@TODO
def test_camino_feliz_completado():
    """cargo 201 + abono 201 -> completado, 2 rows in pagos_movimientos, payer -X, payee +X."""


@TODO
def test_sin_saldo_rechazado_sin_cargo():
    """cargo 409 -> rechazado, nothing charged, no abono attempted."""


@TODO
def test_claves_derivadas_del_pago():
    """Banco receives Idempotency-Key '{id}:cargo' and '{id}:abono', never random."""


@TODO
def test_duda_reintenta_con_la_misma_clave():
    """cargo times out -> still pendiente, intentos=1, proximo in the future; next try reuses the key."""


@TODO
def test_falla_despues_de_aplicar_no_cobra_dos_veces():
    """Banco applies the cargo but the answer is lost -> retry with same key -> charged once."""


@TODO
def test_abono_imposible_compensa():
    """abono 404 -> compensa -> rechazado; payer gets the money back; total unchanged."""


@TODO
def test_compensa_reintenta_siempre():
    """Banco down during compensa -> stays in compensa, never marked final until it succeeds."""


@TODO
def test_reembolso_completo():
    """completado + paso reembolso_cargo -> reembolsado; payee -X, payer +X."""


@TODO
def test_lease_dos_workers_no_cogen_el_mismo():
    """Two reclamar_lote() with different dueno never return the same id."""


@TODO
def test_lease_caducado_lo_recoge_otro():
    """A worker dies holding a lease -> after LEASE_SEGUNDOS another claims it."""


@TODO
def test_eventos_en_el_outbox():
    """completado -> pago.completado in outbox for creator and notificaciones, same transaction."""
