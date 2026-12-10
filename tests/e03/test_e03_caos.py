"""E03 · Our own chaos test (milestone R5), runs in CI. OWNER: Pablo.

Many payments + the fake Banco failing at random (down, slow, applied-but-lost) while the
worker runs. At the end, the teacher's invariants must hold.
"""
import pytest


@pytest.mark.skip(reason="TODO Pablo")
def test_caos_el_dinero_cuadra():
    """N payments with random amounts and BancoFalso switches flipping during the run. Assert:
      - falso.total() unchanged (money neither created nor lost)
      - every completado has exactly one cargo and one abono of the same amount
      - no rechazado leaves an uncompensated cargo
      - no Idempotency-Key moved money twice
      - nothing stuck: every payment reaches paso 'fin' once the Banco comes back
    """
