"""Modelos HTTP del Centro de Emergencias 112."""
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class EstadoIncidente(StrEnum):
    RECIBIDO = "recibido"
    ASIGNADO = "asignado"
    EN_CAMINO = "en_camino"
    CERRADO = "cerrado"


class NuevoIncidente(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ubicacion: str = Field(min_length=1, max_length=200)
    gravedad: int = Field(ge=1, le=5)
    descripcion: str = Field(min_length=1, max_length=200)


class EstadoDeIncidente(BaseModel):
    id: str
    estado: EstadoIncidente


class Error(BaseModel):
    error: str
    detalle: str
