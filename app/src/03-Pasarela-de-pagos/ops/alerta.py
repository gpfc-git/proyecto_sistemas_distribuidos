"""R4: una alerta. RESPONSABLE: Gonzalo. Por qué estas condiciones: DESIGN.md, D15.

Cada ALERTA_SEGUNDOS lee los contadores de la auditoría directamente de la base compartida (sin token de
inspector) y cronometra /metricas a través de nginx, y escribe una línea JSON con "nivel": "ALERTA" cuando algo va mal:
    docker compose logs -f alerta | grep ALERTA

Ejecutar:  python -m app.src.03-Pasarela-de-pagos.ops.alerta
"""
import logging
import os
import sqlite3
import time

import httpx

from app import config
from app.comun import db

from ..api import informes
from . import respaldo

UMBRAL_MS = float(os.environ.get("ALERTA_LENTO_MS", "1000"))
SEGUNDOS = float(os.environ.get("ALERTA_SEGUNDOS", "15"))
REPETIR = float(os.environ.get("ALERTA_REPETIR", "300"))
URL = os.environ.get("ALERTA_URL", "http://lb")

ALERTA = 45                                   # entre ERROR (40) y CRITICAL (50)
logging.addLevelName(ALERTA, "ALERTA")        # el campo "nivel" del registro JSON sale como ALERTA
log = logging.getLogger("alerta")


def revisar(auditoria: dict | None, ms: float | None, umbral_ms: float = UMBRAL_MS, perdidos: int = 0) -> dict[str, str]:
    """Las alertas activas, {nombre: mensaje}. auditoria=None: no se puede leer la base.
    ms: lo que ha tardado /metricas ahora mismo; None si no ha contestado bien. perdidos: respaldo.perdidos()."""
    activas = {}
    if auditoria is None:
        activas["base"] = "no se puede leer la base de datos: si no se resuelve sola, restaurar la última copia (D8)"
    else:
        if perdidos:
            activas["base"] = f"base perdida: faltan {perdidos} pagos de la última copia; restaurarla (D8)"
        if auditoria["completados_sin_cargo_o_abono"] or auditoria["rechazados_con_cargo_sin_compensar"]:
            activas["dinero"] = (f"reglas de integridad rotas: completados_sin_cargo_o_abono="
                                 f"{auditoria['completados_sin_cargo_o_abono']}, rechazados_con_cargo_sin_compensar="
                                 f"{auditoria['rechazados_con_cargo_sin_compensar']}")
        if auditoria["atascados"]:
            activas["atascados"] = f"atascados={auditoria['atascados']}: el Banco falla en el mismo paso (D14)"
    if ms is None:
        activas["sin_respuesta"] = f"{URL}/metricas no contesta bien: réplicas, nginx o base caídos"
    elif ms > umbral_ms:
        activas["lento"] = f"/metricas ha tardado {ms:.0f} ms > {umbral_ms:g}"
    return activas


class Avisador:
    """ALERTA al empezar y cada `repetir` segundos mientras dure; INFO 'resuelta' al acabar."""

    def __init__(self, repetir: float = REPETIR, reloj=time.monotonic):
        self.repetir, self.reloj = repetir, reloj
        self.avisadas: dict[str, float] = {}      # nombre -> cuándo se avisó por última vez

    def procesar(self, activas: dict[str, str]) -> None:
        ahora = self.reloj()
        for nombre, mensaje in activas.items():
            if nombre not in self.avisadas or ahora - self.avisadas[nombre] >= self.repetir:
                log.log(ALERTA, mensaje)
                self.avisadas[nombre] = ahora
        # Sin una base fiable no sabemos nada de estas dos: siguen como estaban.
        sin_datos = {"dinero", "atascados"} if "base" in activas else set()
        for nombre in set(self.avisadas) - set(activas) - sin_datos:
            log.info("resuelta: %s", nombre)
            del self.avisadas[nombre]


def vuelta(avisador: Avisador) -> None:
    """Una comprobación. La base y /metricas fallan por separado: perder una no calla la alerta de la otra."""
    perdidos = 0
    try:
        with db.lectura() as c:
            auditoria = informes.auditoria(c)
        perdidos = respaldo.perdidos(config.DB_RUTA, respaldo.DIRECTORIO)
    except (sqlite3.Error, OSError) as error:
        log.warning("base: %s", error)
        auditoria = None
    try:
        # El tiempo de esta petición, no el p99 de /metricas: aquel es de un solo proceso y tarda horas en olvidar un ataque.
        ms = httpx.get(f"{URL}/metricas", timeout=3).raise_for_status().elapsed.total_seconds() * 1000
    except httpx.HTTPError:
        ms = None
    avisador.procesar(revisar(auditoria, ms, perdidos=perdidos))


def bucle() -> None:
    avisador = Avisador()
    while True:
        try:
            vuelta(avisador)
        except Exception as error:                # nunca morir
            log.warning("alerta: %s", error)
        time.sleep(SEGUNDOS)


if __name__ == "__main__":
    from app.comun import registro
    registro.configurar()
    bucle()
