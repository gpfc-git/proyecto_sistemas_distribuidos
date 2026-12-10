"""Pago de siniestros en segundo plano a través de Pagos (P03). Dueño: Alejandro.

Ficha P07, modo degradado: «el pago de siniestros puede ir en diferido». Por eso no se paga dentro del
POST /v1/siniestros, sino aquí, en un hilo aparte: si Pagos se cae, los siniestros esperan y la
cobertura (que es lo crítico) sigue contestando.

Ciclo de un siniestro:  pendiente → en_pago (ya tiene pago_id) → pagado | rechazado

Invariante de la ficha: siniestros pagados = pagos completados a favor del hospital.
  · La Idempotency-Key del pago es «siniestro-<id>»: si reintentamos, o si las DOS réplicas intentan pagar
    el mismo siniestro a la vez, Pagos ve la misma clave y devuelve el mismo pago. Nunca se paga dos veces.
  · Un siniestro solo pasa a «pagado» cuando Pagos dice «completado».
"""
import logging
import os
import threading
import time

import httpx

from app import config
from app.comun import cliente, db, eventos

log = logging.getLogger("pagador")

INTERVALO = 2.0      # segundos entre vueltas
LOTE = 10            # siniestros por vuelta, para no saturar a Pagos

_arrancado = threading.Event()


def _ibans() -> tuple[str, str]:
    """Quién paga (nosotros) y quién cobra (el hospital). Se acuerdan con Pagos, Banco y Hospital
    y van en variables de entorno, nunca en el código."""
    return os.environ.get("IBAN_ASEGURADORA", ""), os.environ.get("IBAN_HOSPITAL", "")


def configurado() -> bool:
    return bool(config.url_de("pagos") and all(_ibans()))


def _pedir_pago(s: dict) -> tuple[str | None, str | None]:
    """POST /v1/pagos con la clave del siniestro. Devuelve (pago_id, estado) o (None, None) si Pagos lo rechaza."""
    pagador_iban, cobrador_iban = _ibans()
    r = cliente.llamar("pagos", "POST", "/v1/pagos", clave=f"siniestro-{s['id']}", json={
        "pagador_iban": pagador_iban, "cobrador_iban": cobrador_iban, "importe_cent": s["importe_cent"],
        "concepto": f"siniestro {s['id']} (ingreso {s['ingreso']})"})
    if r.status_code not in (200, 201):
        log.warning("pagos no acepta el siniestro %s: %s %s", s["id"], r.status_code, r.text[:200])
        return None, None
    d = r.json()
    with db.transaccion() as c:
        # «AND estado='pendiente'»: si la otra réplica ya lo movió, no lo pisamos
        c.execute("UPDATE siniestros SET estado='en_pago', pago_id=? WHERE id=? AND estado='pendiente'",
                  (d["id"], s["id"]))
    return d["id"], d.get("estado")


def _cerrar(s: dict, pago_id: str, estado_pago: str) -> None:
    """Pasa el siniestro a pagado o rechazado. El evento va en la MISMA transacción (outbox, sesión 8)."""
    if estado_pago == "completado":
        with db.transaccion() as c:
            cur = c.execute("UPDATE siniestros SET estado='pagado', pago_id=? WHERE id=? AND estado!='pagado'",
                            (pago_id, s["id"]))
            if cur.rowcount == 1:          # solo quien lo cambia de verdad publica el evento: uno y solo uno
                eventos.publicar(c, "hospital", "siniestro.pagado", {
                    "siniestro": s["id"], "poliza": s["poliza"], "ingreso": s["ingreso"],
                    "importe_cent": s["importe_cent"], "pago": pago_id})
        log.info("siniestro %s pagado (pago %s)", s["id"], pago_id)
    elif estado_pago == "rechazado":
        # No se reintenta: un pago nuevo podría acabar cobrando dos veces. Queda a la vista para revisarlo.
        with db.transaccion() as c:
            c.execute("UPDATE siniestros SET estado='rechazado' WHERE id=? AND estado!='pagado'", (s["id"],))
        log.warning("siniestro %s: pago %s rechazado", s["id"], pago_id)
    # pendiente o cargado: la saga de Pagos sigue en marcha; lo miramos en la siguiente vuelta


def _procesar(s: dict) -> None:
    pago_id, estado = s["pago_id"], None
    if not pago_id:
        pago_id, estado = _pedir_pago(s)
        if not pago_id:
            return
    if estado not in ("completado", "rechazado"):
        r = cliente.llamar("pagos", "GET", f"/v1/pagos/{pago_id}")
        if r.status_code != 200:
            return
        estado = r.json().get("estado")
    _cerrar(s, pago_id, estado)


def una_vuelta() -> int:
    """Procesa un lote de siniestros pendientes o en pago. Devuelve cuántos ha mirado."""
    if not configurado():
        return 0
    with db.lectura() as c:
        filas = [dict(f) for f in c.execute(
            "SELECT id, poliza, ingreso, importe_cent, estado, pago_id FROM siniestros "
            "WHERE estado IN ('pendiente', 'en_pago') ORDER BY creado LIMIT ?", (LOTE,))]
    for s in filas:
        try:
            _procesar(s)
        except (cliente.CircuitoAbierto, httpx.HTTPError) as e:
            # Pagos caído o lento: modo degradado. El siniestro se queda como está y se reintenta luego.
            log.info("pagos no disponible (%s): siniestros en espera", type(e).__name__)
            break
    return len(filas)


def arrancar() -> None:
    """Arranca el hilo una sola vez por proceso. PAGADOR_HILO=0 lo desactiva (pruebas)."""
    if os.environ.get("PAGADOR_HILO", "1") == "0" or _arrancado.is_set():
        return
    _arrancado.set()

    def bucle():
        while True:
            try:
                una_vuelta()
            except Exception as e:            # nunca dejar morir el hilo
                log.warning("pagador: %s", e)
            time.sleep(INTERVALO)
    threading.Thread(target=bucle, daemon=True, name="pagador").start()
