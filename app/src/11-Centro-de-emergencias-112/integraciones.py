"""Adaptadores de salida del 112. El núcleo conserva el control del incidente."""

import sqlite3
from dataclasses import dataclass
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app import config
from app.comun import cliente, eventos

from . import transporte
from .cola import Reserva


@dataclass(frozen=True)
class ResultadoAsignacion:
    estado: Literal["asignado", "pendiente", "fallo_controlado"]
    motivo: str
    referencia_asignacion: str | None = None


def interpretar_camas(cuerpo: object) -> dict[str, int]:
    """Lee la respuesta actual de P06 y el mapa plano de las simulaciones."""
    if isinstance(cuerpo, dict) and "libres_por_planta" in cuerpo:
        cuerpo = cuerpo["libres_por_planta"]
    if not isinstance(cuerpo, dict) or any(
        not planta.strip() or type(libres) is not int or libres < 0
        for planta, libres in cuerpo.items()
    ):
        raise ValueError("Se esperaba un mapa de plantas a cantidades no negativas")
    return cuerpo


def asignar(incidente: Reserva) -> ResultadoAsignacion:
    """Consulta disponibilidad. Invocar fuera de transacciones y peticiones HTTP.

    La consulta actual no requiere datos del incidente. La disponibilidad
    de camas no confirma una asignación coordinada con Hospital.
    """
    base = config.url_de("hospital")
    if not base:
        return ResultadoAsignacion("fallo_controlado", "hospital_sin_configurar")
    if not transporte.destino_autorizado("hospital", base):
        return ResultadoAsignacion("fallo_controlado", "hospital_transporte_inseguro")
    if not transporte.identidad_protegida():
        return ResultadoAsignacion("fallo_controlado", "identidad_transporte_inseguro")
    if cliente.circuito("hospital").estado == "abierto":
        return ResultadoAsignacion("fallo_controlado", "circuito_abierto")

    try:
        respuesta = transporte.llamar("hospital", "GET", "/v1/camas")
    except cliente.CircuitoAbierto:
        return ResultadoAsignacion("fallo_controlado", "circuito_abierto")
    except httpx.TimeoutException:
        return ResultadoAsignacion("fallo_controlado", "timeout")
    except httpx.HTTPStatusError:
        return ResultadoAsignacion("fallo_controlado", "error_http")
    except httpx.RequestError:
        return ResultadoAsignacion("fallo_controlado", "dependencia_no_disponible")
    except (ValueError, KeyError, TypeError):
        return ResultadoAsignacion("fallo_controlado", "respuesta_identidad_invalida")

    if respuesta.status_code != 200:
        return ResultadoAsignacion("fallo_controlado", "error_http")
    try:
        camas = interpretar_camas(respuesta.json())
    except ValueError:
        return ResultadoAsignacion("fallo_controlado", "respuesta_camas_invalida")
    if not any(camas.values()):
        return ResultadoAsignacion("pendiente", "sin_camas")
    return ResultadoAsignacion("pendiente", "pendiente_confirmacion_hospital")


class DatosIncidenteAsignado(BaseModel):
    """Identificación y gravedad del incidente en el aviso de asignación."""

    model_config = ConfigDict(strict=True, str_strip_whitespace=True, frozen=True)
    incidente_id: str = Field(min_length=1)
    gravedad: int = Field(ge=1, le=5)


class DatosAvisoAsignacion(DatosIncidenteAsignado):
    """Datos del aviso acordados con Notificaciones y Hospital."""

    llamante: Annotated[str, StringConstraints(strip_whitespace=False)]
    prioridad: Literal["alta"] = "alta"


def encolar_incidente_asignado(
    c: sqlite3.Connection, datos: DatosIncidenteAsignado, *,
    destino: Literal["notificaciones", "hospital"] = "notificaciones",
) -> str:
    """Encolar una vez al ganar la transición a asignado, dentro de su transacción."""
    if not c.in_transaction:
        raise RuntimeError("La publicación requiere la transacción de asignación")
    if destino not in ("notificaciones", "hospital"):
        raise ValueError("Destino de incidente.asignado no admitido")
    return eventos.publicar(c, destino, "incidente.asignado", datos.model_dump())


def persistir_aviso_asignacion(c: sqlite3.Connection, reserva: Reserva) -> None:
    """Guarda los avisos en la misma transacción que confirma el incidente."""
    datos = DatosAvisoAsignacion(incidente_id=reserva.incidente_id, gravedad=reserva.gravedad, llamante=reserva.dueno)
    encolar_incidente_asignado(c, datos)
    if transporte.avisos_hospital_habilitados():
        encolar_incidente_asignado(c, datos, destino="hospital")
