"""Quién puede qué en la Aseguradora. Defensa frente a MOVIMIENTO LATERAL. Dueño: Alejandro.

El token de cualquier servicio de la ciudad lleva el rol «servicio». Si a uno le roban el token (Banco,
Hacienda...), con solo mirar el rol podría crearnos siniestros, leerlos o consultar coberturas. Por eso
aquí no basta el rol: también importa QUIÉN es (el «sub» del token).

  · Hospital = un token de rol servicio cuyo sub está en HOSPITAL_SUB (.env, por defecto servicio-hospital;
    se admiten varios separados por comas). Es el único que crea siniestros y consulta coberturas.
  · IBAN autorizados = IBAN_HOSPITAL e IBANS_HOSPITAL (.env, separados por comas). El pagador SOLO paga
    a uno de ellos. Si llega un siniestro con otro IBAN (un alta.medica falsa colada por /v1/eventos,
    que es común y no nos dice quién lo manda), queda «retenido» y no se paga: no se puede desviar dinero.

Se leen del entorno en cada llamada: así se pueden cambiar sin tocar código (y en las pruebas).
"""
import logging
import os

from fastapi import Depends, HTTPException

from app.comun import auth

log = logging.getLogger("seguridad")


def _lista(variable: str, defecto: str = "") -> set[str]:
    return {x.strip() for x in os.environ.get(variable, defecto).split(",") if x.strip()}


def subs_hospital() -> set[str]:
    return _lista("HOSPITAL_SUB", "servicio-hospital")


def ibans_autorizados() -> set[str]:
    return _lista("IBAN_HOSPITAL") | _lista("IBANS_HOSPITAL")


def es_hospital(u: dict) -> bool:
    return u.get("rol") == "servicio" and u.get("sub") in subs_hospital()


def es_inspector(u: dict) -> bool:
    return u.get("rol") == "inspector"


def solo(*permitidos):
    """Dependencia de FastAPI: deja pasar si el usuario cumple alguna de las condiciones; si no, 403
    (y queda en el registro: un servicio que no es el Hospital llamando aquí es un aviso de ataque)."""
    def comprobar(u: dict = Depends(auth.usuario_actual)) -> dict:
        if not any(p(u) for p in permitidos):
            log.warning("acceso denegado a %s (rol %s)", u.get("sub"), u.get("rol"))
            raise HTTPException(403, {"error": "no_autorizado", "detalle": "solo el Hospital o un inspector"})
        return u
    return comprobar
