"""Validación HTTP y respuestas del contrato de incidentes."""
import sqlite3
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.comun.proteccion import MAX_CUERPO

from .autenticacion import verificar
from .modelos import Error

_bearer = HTTPBearer(scheme_name="bearer", bearerFormat="JWT RS256 emitido por Identidad", auto_error=False)
_autenticacion = {"WWW-Authenticate": "Bearer"}
_sqlite_no_disponible = {
    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_CANTOPEN,
    sqlite3.SQLITE_READONLY, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_FULL,
}

RESPUESTAS_COMUNES = {
    400: {"model": Error, "description": "Entrada no válida"},
    401: {"model": Error, "description": "Sin token, caducado o firma no válida"},
    403: {"model": Error, "description": "No es tu recurso o tu rol"},
    404: {"model": Error, "description": "No existe"},
    429: {"model": Error, "description": "Demasiadas peticiones (Retry-After)"},
    503: {"model": Error, "description": "Degradado (Retry-After)"},
}

RESPUESTAS_ALTA = {
    409: {"model": Error, "description": "Conflicto de Idempotency-Key"},
    413: {"model": Error, "description": "Cuerpo de más de 64 KB"},
}

# FastAPI documenta 422 automáticamente. Estas rutas responden 400 al validar.
OPENAPI_VALIDACION = {"responses": {"422": None}}


def usuario_actual(credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> dict:
    if credenciales is None:
        raise HTTPException(401, {"error": "sin_token", "detalle": "falta Authorization: Bearer <token>"},
                            headers=_autenticacion)
    try:
        return verificar(credenciales.credentials.strip())
    except HTTPException as error:
        raise HTTPException(error.status_code, error.detail, headers=_autenticacion) from error


class RutaIncidentes(APIRoute):
    def get_route_handler(self):
        atender = super().get_route_handler()

        async def con_limites(request: Request):
            longitud = 0

            async def recibir():
                nonlocal longitud
                mensaje = await request.receive()
                longitud += len(mensaje.get("body", b""))
                if longitud > MAX_CUERPO:
                    raise HTTPException(413, {"error": "cuerpo_demasiado_grande", "detalle": f"máximo {MAX_CUERPO} bytes"})
                return mensaje

            try:
                return await atender(Request(request.scope, receive=recibir))
            except RequestValidationError:
                raise HTTPException(400, {"error": "entrada_no_valida", "detalle": "revisa el cuerpo y los parámetros"}) from None
            except sqlite3.OperationalError as error:
                # El ROLLBACK común puede enmascarar un BEGIN fallido en la excepción original.
                codigos = (getattr(e, "sqlite_errorcode", 0) & 0xFF for e in (error, error.__context__))
                if any(codigo in _sqlite_no_disponible for codigo in codigos):
                    raise HTTPException(503, {"error": "base_no_disponible", "detalle": "reintenta la petición"},
                                        headers={"Retry-After": "1"}) from error
                raise

        return con_limites
