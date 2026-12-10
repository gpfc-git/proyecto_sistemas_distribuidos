"""The payment saga: cargo -> abono, with compensation. OWNER: Pablo.

Runs in a background thread in EVERY process (2 replicas x 2 uvicorn workers = 4). They all
share one SQLite file, so a payment is only worked on after claiming it (lease). DESIGN.md, D2.

State machine (DESIGN.md, D3):

  paso=cargo            Banco 201 -> estado=cargado,   paso=abono
                        Banco 409/404 -> estado=rechazado, paso=fin   (nothing was charged)
                        unknown  -> retry same key later, never guess
  paso=abono            Banco 201 -> estado=completado, paso=fin
                        Banco 4xx (definitive) -> paso=compensa
                        unknown  -> retry same key later
  paso=compensa         Banco 201 -> estado=rechazado, paso=fin
                        unknown  -> retry same key later, forever (money is at stake)
  paso=reembolso_cargo  Banco 201 -> paso=reembolso_abono
                        Banco 409 -> back to completado, paso=fin (refund failed; say why in motivo)
  paso=reembolso_abono  Banco 201 -> estado=reembolsado, paso=fin
                        unknown  -> retry same key later, forever

Every confirmed Banco step is also written to pagos_movimientos. Every final state publishes
its event through saga/avisos.py, IN THE SAME TRANSACTION as the state change (outbox).
"""
from ..core import modelo  # noqa: F401  (states, steps, clave_banco)

INTERVALO = 0.5          # seconds between worker loops
LEASE_SEGUNDOS = 10      # a claimed payment is ours for this long; longer than one Banco call (2 s x 3)
LOTE = 10                # payments claimed per loop


def reclamar_lote(dueno: str) -> list[str]:
    """Claim up to LOTE payments with paso != 'fin', proximo <= now and an expired lease.
    One db.transaccion() (BEGIN IMMEDIATE), so two workers never get the same payment.

    TODO (Pablo)
    """
    raise NotImplementedError


def avanzar(pago_id: str, dueno: str) -> None:
    """Run ONE step of ONE payment: call the Banco OUTSIDE any transaction, then save the
    result in a transaction that also checks we still own the lease.

    TODO (Pablo)
    """
    raise NotImplementedError


def aplazar(pago_id: str, dueno: str, motivo: str) -> None:
    """Unknown result: intentos += 1, proximo = now + exponential backoff with jitter, free the lease.

    TODO (Pablo)
    """
    raise NotImplementedError


def arrancar_worker() -> None:
    """Start the daemon thread: loop reclamar_lote() + avanzar(), never let it die
    (catch and log, like app/comun/eventos.py does). The thread may start before the schema
    exists: the first loops will fail and that is fine.

    TODO (Pablo). Until then it does nothing, so the service still boots.
    """
