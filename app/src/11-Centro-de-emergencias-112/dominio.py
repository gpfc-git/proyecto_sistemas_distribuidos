"""Puntos de entrada del dominio P08 para el cargador de equipos."""
import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from app.comun import db
from app.comun.idempotencia import ejecutar_idempotente, huella

from . import cola, repositorio
from .http_incidentes import OPENAPI_VALIDACION, RESPUESTAS_ALTA, RESPUESTAS_COMUNES, RutaIncidentes, usuario_actual
from .modelos import EstadoDeIncidente, NuevoIncidente
from .repositorio import auditoria as auditoria

ESQUEMA = repositorio.ESQUEMA + cola.ESQUEMA
DEPENDENCIAS = ["hospital", "notificaciones", "identidad"]
router = APIRouter(prefix="/v1", route_class=RutaIncidentes, responses=RESPUESTAS_COMUNES)
_RUTA_ALTA = "/v1/incidentes"


@router.post("/incidentes", status_code=201, response_model=EstadoDeIncidente,
             responses=RESPUESTAS_ALTA, openapi_extra=OPENAPI_VALIDACION)
def crear(
    nuevo: NuevoIncidente,
    clave: Annotated[str, Header(alias="Idempotency-Key", max_length=100)],
    usuario: Annotated[dict, Depends(usuario_actual)],
) -> JSONResponse:
    if usuario.get("rol") not in ("ciudadano", "servicio"):
        raise HTTPException(403, {"error": "rol_no_permitido", "detalle": "hace falta ciudadano o servicio"})
    sub = usuario["sub"]
    cuerpo = nuevo.model_dump()
    if clave:
        # WAL deja leer el resultado confirmado mientras otro proceso escribe.
        with db.lectura() as c:
            anterior = c.execute(
                "SELECT ruta, huella, codigo, cuerpo FROM idempotencia WHERE sub=? AND clave=?",
                (sub, clave),
            ).fetchone()
        if anterior is not None:
            if anterior["ruta"] != _RUTA_ALTA or anterior["huella"] != huella(cuerpo):
                raise HTTPException(409, {"error": "clave_reutilizada", "detalle": "misma clave, otra petición"})
            return JSONResponse(json.loads(anterior["cuerpo"]), status_code=anterior["codigo"],
                                headers={"Idempotent-Replayed": "true"})
    # La transacción común vuelve a consultar la clave para resolver altas concurrentes.
    return ejecutar_idempotente(
        clave, sub, _RUTA_ALTA, cuerpo,
        lambda c: repositorio.crear_incidente(c, sub, nuevo).model_dump(mode="json"),
    )


@router.get("/incidentes/{id}", response_model=EstadoDeIncidente, openapi_extra=OPENAPI_VALIDACION)
def consultar(id: str, usuario: Annotated[dict, Depends(usuario_actual)]) -> EstadoDeIncidente:
    with db.lectura() as c:
        incidente = repositorio.obtener_incidente(c, id)
    if incidente is None:
        raise HTTPException(404, {"error": "no_existe", "detalle": "incidente no encontrado"})
    if incidente["dueno"] != usuario["sub"] and usuario.get("rol") != "inspector":
        raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el dueño o un inspector"})
    return EstadoDeIncidente(id=incidente["id"], estado=incidente["estado"])


def al_recibir_evento(c: sqlite3.Connection, evento: dict) -> None:
    """P08 carece de eventos de entrada con efectos en el dominio."""
