"""Eventos que publicamos, a través del outbox de app/comun/eventos.py. RESPONSABLE: Pablo.

  pago.completado, pago.rechazado, pago.reembolsado  ->  notificaciones (avisa al pagador)

Según las fichas del profesor, Notificaciones es el único servicio que consume nuestros eventos;
Hacienda y la Aseguradora preguntan con GET /v1/pagos/{id}. DESIGN.md, D7.
"""
from app import config
from app.comun import eventos

DESTINO = "notificaciones"


def publicar_resultado(conexion, pago, estado: str, motivo: str | None) -> None:
    """Llamar DENTRO de la transacción que cambia el estado: si esa se deshace, el evento también (outbox)."""

    if not config.url_de(DESTINO):   # sin URL (pruebas, desarrollo) no hay a quién avisar
        return
    datos = {"id": pago["id"], "estado": estado, "pagador_iban": pago["pagador_iban"],
             "cobrador_iban": pago["cobrador_iban"], "importe_cent": pago["importe_cent"],
             "concepto": pago["concepto"], "motivo": motivo}
    eventos.publicar(conexion, DESTINO, f"pago.{estado}", datos)
