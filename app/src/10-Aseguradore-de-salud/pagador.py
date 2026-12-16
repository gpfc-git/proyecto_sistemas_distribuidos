"""Pago de siniestros en segundo plano a través de Pagos (P03). Dueño: Alejandro.

Ficha P07, modo degradado: «el pago de siniestros puede ir en diferido». Por eso no se paga dentro del
POST /v1/siniestros, sino aquí, en un hilo aparte: si Pagos se cae, los siniestros esperan y la
cobertura (que es lo crítico) sigue contestando.

Ciclo de un siniestro:  pendiente → en_pago (ya tiene pago_id) → pagado | rechazado | reembolsado

Invariante de la ficha: siniestros pagados = pagos completados a favor del hospital.
  · La Idempotency-Key del pago es «siniestro-<id>»: si reintentamos, o si las DOS réplicas intentan pagar
    el mismo siniestro a la vez, Pagos ve la misma clave y devuelve el mismo pago. Nunca se paga dos veces.
  · Un siniestro solo pasa a «pagado» cuando Pagos dice «completado».

Que un siniestro problemático no atasque la cola (revisión de Iván en la PR #9):
  · Cada siniestro tiene «proximo»: no se vuelve a mirar antes de esa hora, y la vuelta coge los que toca
    ordenados por «proximo». Todo lo que se mira se aplaza un poco, así que la cola va rotando.
  · Si Pagos responde con error a ESE siniestro (un 4xx: IBAN mal, 404...), se suma un intento y la espera
    crece: 2, 4, 8... s, hasta 5 minutos. No se da por perdido: si se corrige el dato, acabará pagándose.
  · Si lo que falla es Pagos entero (no responde, cortacircuitos abierto), no es culpa del siniestro:
    no se suman intentos y se corta la vuelta.
"""
import logging
import os
import threading
import time

import httpx

from app import config
from app.comun import cliente, db, eventos

from . import seguridad

log = logging.getLogger("pagador")

INTERVALO = 2.0       # segundos entre vueltas
LOTE = 10             # siniestros por vuelta, para no saturar a Pagos
REVISAR_EN = 5.0      # saga de Pagos aún en marcha (pendiente, cargado): volver a mirar en 5 s
ESPERA_MAX = 300.0    # tope de la espera creciente tras errores: 5 minutos

_arrancado = threading.Event()


def _iban_aseguradora() -> str:
    """Quién paga (nosotros). Se acuerda con Pagos y Banco y va en el .env, nunca en el código."""
    return os.environ.get("IBAN_ASEGURADORA", "")


def cobrador(s: dict) -> str:
    """Quién cobra: el IBAN que mandó el Hospital en alta.medica; si no vino (POST /v1/siniestros),
    el IBAN_HOSPITAL del .env. Cadena vacía si no hay ninguno.
    OJO: solo se paga si además es un IBAN autorizado (iban_autorizado); si no, el siniestro se retiene."""
    return seguridad.normalizar_iban(s.get("iban_hospital") or os.environ.get("IBAN_HOSPITAL", ""))


ESPERA_LIMITE = 60.0  # un siniestro aplazado por un límite antifraude se vuelve a mirar al minuto


def _parado(s: dict) -> bool:
    """Antes de pedir un pago: ¿lo para alguna defensa? (seguridad.revisar_pago)
      · IBAN no autorizado → «retenido» y no se paga nunca solo.
      · Un límite antifraude → se APLAZA: sigue pendiente y se vuelve a mirar en ESPERA_LIMITE segundos.
    Las dos cosas quedan en el registro de seguridad con su motivo.
    BEGIN IMMEDIATE: las dos réplicas comprueban los límites de una en una."""
    with db.transaccion() as c:
        parada = seguridad.revisar_pago(c, s, cobrador(s))
        if not parada:
            return False
        accion, motivo = parada
        if accion == "retener":
            c.execute("UPDATE siniestros SET estado='retenido' WHERE id=? AND estado='pendiente'", (s["id"],))
            seguridad.anotar("siniestro_retenido", None, f"{s['id']}: {motivo}", c, agrupar=False)
        else:
            c.execute("UPDATE siniestros SET proximo=? WHERE id=?", (time.time() + ESPERA_LIMITE, s["id"]))
            seguridad.anotar("pago_aplazado", None, f"{s['id']}: {motivo}", c, clave=s["id"])
    return True


def configurado() -> bool:
    return bool(config.url_de("pagos") and _iban_aseguradora())


def espera(intentos: int) -> float:
    """Espera exponencial tras «intentos» errores: 2, 4, 8... s, con tope de 5 minutos."""
    return min(ESPERA_MAX, 2.0 ** intentos)


def _aplazar(s: dict, error: bool) -> None:
    """Deja el siniestro para más tarde. Con error, suma un intento y la espera crece."""
    with db.transaccion() as c:
        if error:
            c.execute("UPDATE siniestros SET intentos=intentos+1, proximo=? WHERE id=?",
                      (time.time() + espera(s["intentos"] + 1), s["id"]))
        else:
            c.execute("UPDATE siniestros SET proximo=? WHERE id=?", (time.time() + REVISAR_EN, s["id"]))


def _pedir_pago(s: dict) -> tuple[str | None, str | None]:
    """POST /v1/pagos con la clave del siniestro. Devuelve (pago_id, estado) o (None, None) si Pagos lo rechaza."""
    r = cliente.llamar("pagos", "POST", "/v1/pagos", clave=f"siniestro-{s['id']}", json={
        "pagador_iban": _iban_aseguradora(), "cobrador_iban": cobrador(s), "importe_cent": s["importe_cent"],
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


def _cerrar(s: dict, pago_id: str, estado_pago: str) -> bool:
    """Pasa el siniestro a su estado final si Pagos ya ha terminado. Devuelve False si la saga sigue en marcha.
    El evento va en la MISMA transacción que el cambio (outbox, sesión 8)."""
    if estado_pago == "completado":
        with db.transaccion() as c:
            cur = c.execute("UPDATE siniestros SET estado='pagado', pago_id=? WHERE id=? AND estado!='pagado'",
                            (pago_id, s["id"]))
            if cur.rowcount == 1:          # solo quien lo cambia de verdad publica el evento: uno y solo uno
                eventos.publicar(c, "hospital", "siniestro.pagado", {
                    "siniestro": s["id"], "poliza": s["poliza"], "ingreso": s["ingreso"],
                    "importe_cent": s["importe_cent"], "pago": pago_id})
        log.info("siniestro %s pagado (pago %s)", s["id"], pago_id)
        return True
    if estado_pago in ("rechazado", "reembolsado"):
        # No se reintenta: un pago nuevo podría acabar cobrando dos veces. Queda a la vista para revisarlo.
        # Tampoco cuenta en pagados_cent: un pago rechazado o devuelto no es un pago completado.
        with db.transaccion() as c:
            c.execute("UPDATE siniestros SET estado=? WHERE id=?", (estado_pago, s["id"]))
        log.warning("siniestro %s: pago %s %s", s["id"], pago_id, estado_pago)
        return True
    return False                            # pendiente o cargado: la saga de Pagos sigue en marcha


def _procesar(s: dict) -> None:
    pago_id, estado = s["pago_id"], None
    if not pago_id:
        if not cobrador(s):
            log.warning("siniestro %s sin IBAN del hospital: no se puede pagar todavía", s["id"])
            return _aplazar(s, error=True)
        if _parado(s):
            return
        pago_id, estado = _pedir_pago(s)
        if not pago_id:
            return _aplazar(s, error=True)
    if estado not in ("completado", "rechazado", "reembolsado"):
        r = cliente.llamar("pagos", "GET", f"/v1/pagos/{pago_id}")
        if r.status_code != 200:
            log.warning("pagos no da el estado del pago %s: %s", pago_id, r.status_code)
            return _aplazar(s, error=True)
        estado = r.json().get("estado")
    if not _cerrar(s, pago_id, estado):
        _aplazar(s, error=False)


def una_vuelta() -> int:
    """Procesa un lote de siniestros pendientes o en pago a los que ya les toca. Devuelve cuántos ha mirado."""
    if not configurado():
        return 0
    with db.lectura() as c:
        filas = [dict(f) for f in c.execute(
            "SELECT rowid AS fila, id, poliza, ingreso, importe_cent, estado, pago_id, intentos, iban_hospital, creado "
            "FROM siniestros "
            "WHERE estado IN ('pendiente', 'en_pago') AND proximo <= ? ORDER BY proximo, creado, rowid LIMIT ?",
            (time.time(), LOTE))]
    for s in filas:
        try:
            _procesar(s)
        except (cliente.CircuitoAbierto, httpx.HTTPError) as e:
            # Pagos caído o lento: modo degradado. No es culpa del siniestro: sin sumar intentos, se reintenta luego.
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
