"""Avisos al paciente por Notificaciones (P02). (Kevin).

Llamada directa a POST /v1/notificaciones. Nunca debe romper un ingreso o un alta:
si falla, se ignora (modo degradado). Sin datos clínicos en el texto.
"""
import os
import threading

from app.comun import cliente

_token = {"valor": None}


def _token_servicio(renovar: bool = False) -> str:
    """Token de servicio-hospital pedido a Identidad. Usuario y clave en el .env, nunca en Git."""
    if _token["valor"] is None or renovar:
        r = cliente.llamar("identidad", "POST", "/v1/tokens", intentos=1,  # REVISAR firma de cliente.llamar
                           json={"usuario": os.environ["SERVICIO_USUARIO"], "clave": os.environ["SERVICIO_CLAVE"]})
        _token["valor"] = r.json()["token"]                                # REVISAR nombre del campo
    return _token["valor"]


def _enviar(paciente: str, texto: str, clave: str, prioridad: str) -> None:
    cuerpo = {"destinatario": paciente, "canal": "push", "texto": texto[:200], "prioridad": prioridad}
    try:
        for renovar in (False, True):
            r = cliente.llamar("notificaciones", "POST", "/v1/notificaciones", intentos=1,   # REVISAR firma
                               json=cuerpo,
                               headers={"Authorization": f"Bearer {_token_servicio(renovar)}",
                                        "Idempotency-Key": clave[:100]})
            if r.status_code != 401:
                break
    except Exception:
        pass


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
