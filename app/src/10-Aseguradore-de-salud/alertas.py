"""Alertas (hito R4: «Métricas RED, registros JSON y una alerta»). Dueño: Alejandro.

Un vigilante (un hilo por réplica) mira cada INTERVALO segundos cómo está el servicio y, si algo va mal,
lanza una ALERTA: una línea de registro JSON con nivel ERROR y el campo «alerta» (la que se busca en los
registros), y aparece en GET /v1/alertas (solo inspector). Cuando se arregla, otra línea «resuelta».
Solo avisa al cambiar de estado: una alerta que sigue activa no llena los registros.

Qué vigila (umbrales en el .env):
  · pagos_atascados          siniestros sin pagar más de ALERTA_PAGO_MIN minutos (por defecto 10):
                             Pagos caído o rechazándonos. El dinero no le llega al Hospital.
  · dependencia_caida_<x>    el cortacircuitos de Pagos o de Identidad está abierto.
  · errores_5xx              han aparecido errores 5xx nuevos desde la última vuelta.
  · latencia_alta            p99 por encima de ALERTA_P99_MS (por defecto 300 ms, el objetivo de la cobertura),
                             solo si hay peticiones suficientes para que el p99 signifique algo.
  · siniestros_retenidos     hay siniestros retenidos por las defensas: posible fraude, hay que mirarlos.
"""
import logging
import os
import threading
import time
from collections import deque

from fastapi import APIRouter, Depends

from app.comun import cliente, db, proteccion

from . import seguridad
from . import documentacion as doc

log = logging.getLogger("alertas")

router = APIRouter(prefix="/v1")

INTERVALO = 15.0          # segundos entre comprobaciones
MIN_PETICIONES_P99 = 50   # con menos, el p99 es ruido (una sola petición lenta lo dispara)
DEPENDENCIAS = ("pagos", "identidad")

_arrancado = threading.Event()


def _umbral(variable: str, defecto: float) -> float:
    try:
        return float(os.environ.get(variable, defecto))
    except ValueError:
        return defecto


def medir(c) -> dict:
    """La foto del servicio que miran las reglas: datos de SQLite, métricas RED y cortacircuitos."""
    hace = time.time() - _umbral("ALERTA_PAGO_MIN", 10) * 60
    atascados = c.execute("SELECT COUNT(*) FROM siniestros WHERE estado IN ('pendiente','en_pago') AND creado < ?",
                          (hace,)).fetchone()[0]
    retenidos = c.execute("SELECT COUNT(*) FROM siniestros WHERE estado='retenido'").fetchone()[0]
    foto = proteccion.METRICAS.foto()
    return {"atascados": atascados, "retenidos": retenidos, "errores_5xx": foto["errores_5xx"],
            "p99_ms": foto["p99_ms"], "peticiones": foto["peticiones"],
            "circuitos": {d: cliente.circuito(d).estado for d in DEPENDENCIAS}}


def evaluar(ahora: dict, antes: dict) -> dict[str, str]:
    """Las reglas, sin base de datos ni red: {nombre de la alerta: detalle} de las que deberían estar activas."""
    alertas = {}
    if ahora["atascados"]:
        alertas["pagos_atascados"] = f"{ahora['atascados']} siniestros sin pagar desde hace más de " \
                                     f"{_umbral('ALERTA_PAGO_MIN', 10):g} min"
    for dep, estado in ahora["circuitos"].items():
        if estado == "abierto":
            alertas[f"dependencia_caida_{dep}"] = f"cortacircuitos de {dep} abierto"
    nuevos = ahora["errores_5xx"] - antes["errores_5xx"]
    if nuevos > 0:
        alertas["errores_5xx"] = f"{nuevos} errores 5xx nuevos"
    umbral = _umbral("ALERTA_P99_MS", 300)
    if ahora["peticiones"] >= MIN_PETICIONES_P99 and ahora["p99_ms"] > umbral:
        alertas["latencia_alta"] = f"p99 {ahora['p99_ms']} ms (umbral {umbral:g} ms)"
    if ahora["retenidos"]:
        alertas["siniestros_retenidos"] = f"{ahora['retenidos']} siniestros retenidos: posible fraude, revisarlos"
    return alertas


class Vigia:
    """Guarda qué alertas están activas y avisa solo cuando una empieza o se resuelve."""

    def __init__(self):
        self.activas: dict[str, dict] = {}
        self.historial: deque = deque(maxlen=100)
        self.antes: dict | None = None
        self.lock = threading.Lock()

    def comprobar(self) -> dict:
        with db.lectura() as c:
            ahora = medir(c)
        nuevas = evaluar(ahora, self.antes or ahora)
        self.antes = ahora
        cuando = time.time()
        with self.lock:
            for nombre, detalle in nuevas.items():
                if nombre not in self.activas:
                    self.activas[nombre] = {"alerta": nombre, "detalle": detalle, "desde": cuando}
                    self.historial.append({"alerta": nombre, "estado": "activa", "detalle": detalle, "cuando": cuando})
                    log.error("ALERTA: %s", detalle, extra={"extra_json": {"alerta": nombre, "estado": "activa"}})
                else:
                    self.activas[nombre]["detalle"] = detalle
            for nombre in [n for n in self.activas if n not in nuevas]:
                del self.activas[nombre]
                self.historial.append({"alerta": nombre, "estado": "resuelta", "detalle": "", "cuando": cuando})
                log.warning("alerta resuelta: %s", nombre, extra={"extra_json": {"alerta": nombre, "estado": "resuelta"}})
        return dict(self.activas)

    def foto(self) -> dict:
        with self.lock:
            return {"activas": list(self.activas.values()), "historial": list(self.historial)[::-1]}


VIGIA = Vigia()


@router.get("/alertas", tags=[doc.INSPECTOR], summary="Alertas activas e historial",
            description="Pagos atascados, cortacircuitos abierto, errores 5xx, p99 por encima de 300 ms o siniestros retenidos. "
                        "Cada réplica vigila por su cuenta.",
            responses=doc.respuestas(401, 403, 429))
def alertas(u: dict = Depends(seguridad.solo(seguridad.es_inspector))):
    """Alertas activas e historial de ESTA réplica (cada réplica vigila por su cuenta)."""
    return VIGIA.foto()


def arrancar() -> None:
    """Arranca el vigilante una sola vez por proceso. ALERTAS_HILO=0 lo desactiva (pruebas)."""
    if os.environ.get("ALERTAS_HILO", "1") == "0" or _arrancado.is_set():
        return
    _arrancado.set()

    def bucle():
        while True:
            try:
                VIGIA.comprobar()
            except Exception as e:            # nunca dejar morir el hilo
                log.warning("vigilante: %s", e)
            time.sleep(INTERVALO)
    threading.Thread(target=bucle, daemon=True, name="alertas").start()
