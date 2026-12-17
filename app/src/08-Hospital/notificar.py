"""Avisos al paciente por Notificaciones (P02). (Kevin).

Llamada directa a POST /v1/notificaciones con cliente.llamar, que ya pone el token de servicio
y recibe la clave de idempotencia con clave=. Nunca debe romper un ingreso o un alta: si falla,
queda registrado en el log y se sigue (modo degradado). Sin datos clínicos en el texto.
"""
import logging
import threading

from app.comun import cliente

log = logging.getLogger("hospital")


def _enviar(paciente: str, texto: str, clave: str, prioridad: str) -> None:
    cuerpo = {"destinatario": paciente, "canal": "push", "texto": texto[:200], "prioridad": prioridad}
    try:
        r = cliente.llamar("notificaciones", "POST", "/v1/notificaciones",
                           json=cuerpo, clave=clave[:100])          # REVISAR que acepta json=
        if r.status_code >= 400:
            log.warning("aviso %s rechazado por Notificaciones: %s", clave, r.status_code)
    except Exception:
        log.exception("no se pudo enviar el aviso %s", clave)


def _en_segundo_plano(*args) -> None:
    threading.Thread(target=_enviar, args=args, daemon=True).start()   # no suma latencia a la petición


def ingreso_registrado(res) -> None:
    """Llamar con lo que devuelve ejecutar_idempotente en crear_ingreso."""
    if isinstance(res, dict) and res.get("id") and res.get("paciente"):
        _en_segundo_plano(res["paciente"], "Tu ingreso ya está registrado en el Hospital.",
                          f"hospital-{res['id']}-ingreso", "normal")


def alta_lista(res) -> None:
    """Llamar con lo que devuelve ejecutar_idempotente en dar_alta."""
    if isinstance(res, dict) and res.get("id") and res.get("paciente"):
        _en_segundo_plano(res["paciente"], "Tu alta está lista.", f"hospital-{res['id']}-alta", "normal")
