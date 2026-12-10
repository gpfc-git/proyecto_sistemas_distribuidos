"""E03 · Saga: máquina de estados, llamadas al Banco, leases, eventos. RESPONSABLE: Pablo.

Cada test es una especificación: quitar su skip en el mismo PR que lo implementa.
Patrón: insertar un pago directamente en la tabla, cambiar cliente.llamar por BancoFalso,
llamar a motor.avanzar() a mano (sin hilo), comprobar la fila y falso.llamadas / falso.total().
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
    timeout / 5xx / 429 / CircuitoAbierto -> DUDA. Siempre envía clave_banco(pago_id, paso)."""


@TODO
def test_camino_feliz_completado():
    """cargo 201 + abono 201 -> completado, 2 filas en pagos_movimientos, pagador -X, cobrador +X."""


@TODO
def test_sin_saldo_rechazado_sin_cargo():
    """cargo 409 -> rechazado, no se cobra nada, no se intenta el abono."""


@TODO
def test_claves_derivadas_del_pago():
    """El Banco recibe Idempotency-Key '{id}:cargo' e '{id}:abono', nunca aleatorias."""


@TODO
def test_duda_reintenta_con_la_misma_clave():
    """el cargo da timeout -> sigue pendiente, intentos=1, proximo en el futuro; el siguiente intento reutiliza la clave."""


@TODO
def test_falla_despues_de_aplicar_no_cobra_dos_veces():
    """El Banco aplica el cargo pero se pierde la respuesta -> reintento con la misma clave -> se cobra una vez."""


@TODO
def test_abono_imposible_compensa():
    """abono 404 -> compensa -> rechazado; el pagador recupera el dinero; total sin cambios."""


@TODO
def test_compensa_reintenta_siempre():
    """Banco caído durante compensa -> sigue en compensa, nunca se marca final hasta que salga bien."""


@TODO
def test_reembolso_completo():
    """completado + paso reembolso_cargo -> reembolsado; cobrador -X, pagador +X."""


@TODO
def test_lease_dos_workers_no_cogen_el_mismo():
    """Dos reclamar_lote() con distinto dueno nunca devuelven el mismo id."""


@TODO
def test_lease_caducado_lo_recoge_otro():
    """Un worker muere con un lease -> pasados LEASE_SEGUNDOS otro lo reclama."""


@TODO
def test_eventos_en_el_outbox():
    """completado -> pago.completado en el outbox para el creador y notificaciones, en la misma transacción."""
