"""Eventos que publicamos, a través del outbox de app/comun/eventos.py. RESPONSABLE: Pablo.

  pago.completado   -> el servicio que creó el pago + notificaciones
  pago.rechazado    -> notificaciones (el creador consulta GET /v1/pagos/{id})
  pago.reembolsado  -> el servicio que creó el pago + notificaciones

datos: {id, estado, pagador_iban, cobrador_iban, importe_cent, concepto, motivo?}
DESIGN.md, D7.
"""


def destino_de(creador: str) -> str | None:
    """sub -> nombre del servicio en ciudad.json: 'servicio-hacienda' -> 'hacienda'.
    None si ese servicio no tiene URL (config.url_de() vacío): entonces no le publicamos.

    TODO (Pablo)
    """
    raise NotImplementedError


def publicar_resultado(c, pago: dict, tipo: str) -> None:
    """Llamar DENTRO de la transacción que cambia el estado. Un eventos.publicar() por destino.

    TODO (Pablo)
    """
    raise NotImplementedError
