"""Events we publish, through the outbox in app/comun/eventos.py. OWNER: Pablo.

  pago.completado   -> the service that created the payment + notificaciones
  pago.rechazado    -> notificaciones (the creator polls GET /v1/pagos/{id})
  pago.reembolsado  -> the service that created the payment + notificaciones

datos: {id, estado, pagador_iban, cobrador_iban, importe_cent, concepto, motivo?}
DESIGN.md, D7.
"""


def destino_de(creador: str) -> str | None:
    """sub -> service name in ciudad.json: 'servicio-hacienda' -> 'hacienda'.
    None if that service has no URL (config.url_de() is empty): then we do not publish to it.

    TODO (Pablo)
    """
    raise NotImplementedError


def publicar_resultado(c, pago: dict, tipo: str) -> None:
    """Call INSIDE the transaction that changes the state. One eventos.publicar() per destination.

    TODO (Pablo)
    """
    raise NotImplementedError
