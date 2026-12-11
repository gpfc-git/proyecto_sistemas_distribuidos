"""La saga del pago: cargo -> abono, con compensación. RESPONSABLE: Pablo.

Corre en un hilo de fondo en CADA proceso (2 réplicas x 2 workers de uvicorn = 4). Todos
comparten un único fichero SQLite, así que un pago solo se trabaja tras reclamarlo (lease). DESIGN.md, D2.

Máquina de estados (DESIGN.md, D3):

  paso=cargo            Banco 201 -> estado=cargado,   paso=abono
                        Banco 409/404 -> estado=rechazado, paso=fin   (no se cobró nada)
                        desconocido -> reintentar luego con la misma clave, nunca adivinar
  paso=abono            Banco 201 -> estado=completado, paso=fin
                        Banco 4xx (definitivo) -> paso=compensa
                        desconocido -> reintentar luego con la misma clave
  paso=compensa         Banco 201 -> estado=rechazado, paso=fin
                        desconocido -> reintentar luego con la misma clave, siempre (hay dinero en juego)
  paso=reembolso_cargo  Banco 201 -> paso=reembolso_abono
                        Banco 409 -> vuelve a completado, paso=fin (el reembolso falló; explicarlo en motivo)
  paso=reembolso_abono  Banco 201 -> estado=reembolsado, paso=fin
                        desconocido -> reintentar luego con la misma clave, siempre

Cada paso del Banco confirmado se escribe también en pagos_movimientos. Cada estado final publica
su evento a través de saga/avisos.py, EN LA MISMA TRANSACCIÓN que el cambio de estado (outbox).
"""
from ..core import modelo  # noqa: F401  (estados, pasos, clave_banco)

INTERVALO = 0.5          # segundos entre vueltas del worker
LEASE_SEGUNDOS = 10      # un pago reclamado es nuestro durante este tiempo; más que una llamada al Banco (2 s x 3)
LOTE = 10                # pagos reclamados por vuelta


def reclamar_lote(dueno: str) -> list[str]:
    """Reclamar hasta LOTE pagos con paso != 'fin', proximo <= ahora y lease caducado.
    Un solo db.transaccion() (BEGIN IMMEDIATE), para que dos workers nunca cojan el mismo pago.

    TODO (Pablo)
    """
    raise NotImplementedError


def avanzar(pago_id: str, dueno: str) -> None:
    """Ejecutar UN paso de UN pago: llamar al Banco FUERA de cualquier transacción y luego guardar
    el resultado en una transacción que además compruebe que seguimos teniendo el lease.

    TODO (Pablo)
    """
    raise NotImplementedError


def aplazar(pago_id: str, dueno: str, motivo: str) -> None:
    """Resultado desconocido: intentos += 1, proximo = ahora + backoff exponencial con jitter, liberar el lease.

    TODO (Pablo)
    """
    raise NotImplementedError


def arrancar_worker() -> None:
    """Arrancar el hilo daemon: bucle reclamar_lote() + avanzar(), sin dejarlo morir nunca
    (capturar y registrar, como hace app/comun/eventos.py). El hilo puede arrancar antes de que
    exista el esquema: las primeras vueltas fallarán y no pasa nada.

    TODO (Pablo). Hasta entonces no hace nada, así el servicio sigue arrancando.
    """
