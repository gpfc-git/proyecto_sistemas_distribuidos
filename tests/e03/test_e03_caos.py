"""E03 · Nuestro propio test de caos (hito R5), corre en CI. RESPONSABLE: Pablo.

Muchos pagos + el Banco falso fallando al azar (caído, lento, aplicado-pero-perdido) mientras
corre el worker. Al final se deben cumplir los invariantes del profesor.
"""
import pytest


@pytest.mark.skip(reason="TODO Pablo")
def test_caos_el_dinero_cuadra():
    """N pagos con importes aleatorios y los interruptores de BancoFalso cambiando durante la ejecución. Comprobar:
      - falso.total() sin cambios (ni se crea ni se pierde dinero)
      - todo completado tiene exactamente un cargo y un abono del mismo importe
      - ningún rechazado deja un cargo sin compensar
      - ninguna Idempotency-Key movió dinero dos veces
      - nada atascado: todo pago llega a paso 'fin' cuando vuelve el Banco
    """
