"""Panel de solo lectura alimentado por una consulta coherente del núcleo."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.comun import db

from .http_incidentes import RESPUESTAS_COMUNES, RutaIncidentes, usuario_actual


@dataclass(frozen=True)
class EstadisticasPanel:
    abiertos_por_gravedad: Mapping[int, int | None]
    pendientes: int
    criticos_pendientes: int
    suma_tiempos_asignacion_segundos: float
    asignaciones_con_tiempo: int


class ResumenPanel(BaseModel):
    abiertos_por_gravedad: dict[int, int]
    tiempo_medio_asignacion_segundos: float | None
    pendientes: int
    criticos_pendientes: int


def leer_estadisticas() -> EstadisticasPanel:
    """Una consulta da una instantánea coherente para conteos y duraciones."""
    with db.lectura() as c:
        filas = c.execute(
            """SELECT gravedad,
                      COUNT(CASE WHEN estado <> 'cerrado' THEN 1 END) AS abiertos,
                      COUNT(CASE WHEN estado = 'recibido' THEN 1 END) AS pendientes,
                      SUM(asignado_en - creado) AS suma_tiempos,
                      COUNT(asignado_en) AS con_tiempo
               FROM incidentes
               GROUP BY gravedad"""
        ).fetchall()
    return EstadisticasPanel(
        abiertos_por_gravedad={fila["gravedad"]: fila["abiertos"] for fila in filas},
        pendientes=sum(fila["pendientes"] for fila in filas),
        criticos_pendientes=next((fila["pendientes"] for fila in filas if fila["gravedad"] == 5), 0),
        suma_tiempos_asignacion_segundos=sum(fila["suma_tiempos"] or 0 for fila in filas),
        asignaciones_con_tiempo=sum(fila["con_tiempo"] for fila in filas),
    )


def _inspector(usuario: dict = Depends(usuario_actual)) -> None:
    if usuario.get("rol") != "inspector":
        raise HTTPException(403, {"error": "rol_no_permitido", "detalle": "hace falta inspector"})


def crear_router_panel(estadisticas: Callable[[], EstadisticasPanel]) -> APIRouter:
    router = APIRouter(route_class=RutaIncidentes, responses=RESPUESTAS_COMUNES)

    @router.get("/v1/panel", dependencies=[Depends(_inspector)])
    def panel() -> ResumenPanel:
        datos = estadisticas()
        media = (
            datos.suma_tiempos_asignacion_segundos / datos.asignaciones_con_tiempo
            if datos.asignaciones_con_tiempo else None
        )
        return ResumenPanel(
            abiertos_por_gravedad={
                nivel: datos.abiertos_por_gravedad.get(nivel) or 0
                for nivel in range(1, 6)
            },
            tiempo_medio_asignacion_segundos=media,
            pendientes=datos.pendientes,
            criticos_pendientes=datos.criticos_pendientes,
        )

    return router
