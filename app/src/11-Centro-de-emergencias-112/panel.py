"""Panel de solo lectura alimentado por una consulta coherente del núcleo."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.comun.auth import con_rol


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


def crear_router_panel(estadisticas: Callable[[], EstadisticasPanel]) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/panel", dependencies=[Depends(con_rol("inspector"))])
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
