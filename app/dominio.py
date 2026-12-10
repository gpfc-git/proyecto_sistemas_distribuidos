from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.idempotencia import ejecutar_idempotente
from app import identidad

router = APIRouter() # Le tuvimos que quitar /v1 por jwks

DEPENDENCIAS = ["notificaciones"] # Eventos salientes
ESQUEMA = identidad.ESQUEMA

# No hace falta llamar a red, nosotros somos los que validamos
def _jwks_local(forzar: bool = False) -> dict:
    identidad.iniciar()
    return identidad.claves_publicas(forzar)


auth._cargar_jwks = _jwks_local


def _http(f: identidad.Fallo) -> HTTPException:
    return HTTPException(f.codigo, {"error": f.error, "detalle": f.detalle}, headers=f.headers)


### Esto existe para meter restricciones de seguridad (como el max length)
class Credencial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    usuario: str = Field(min_length=1, max_length=200)
    clave: str = Field(min_length=1, max_length=200)


class NuevoUsuario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=200)
    nombre: str = Field(min_length=1, max_length=200)
    rol: Literal["ciudadano", "profesional"]
    clave: str = Field(min_length=1, max_length=200)


class Rotacion(BaseModel):
    model_config = ConfigDict(extra="allow")
###

@router.post("/v1/tokens")
def tokens(c: Credencial):
    try:
        return identidad.login(c.usuario, c.clave)
    except identidad.Fallo as f:
        raise _http(f)


@router.get("/.well-known/jwks.json")
def jwks():
    identidad.iniciar()
    return JSONResponse(identidad.jwks(), headers={"Cache-Control": "max-age=600"})


@router.post("/v1/usuarios", status_code=201)
def alta_usuario(n: NuevoUsuario, idempotency_key: str | None = Header(default=None, max_length=100),
                 u: dict = Depends(auth.con_rol("servicio", "inspector"))):
    identidad.iniciar()
    salt, h = identidad.hash_clave(n.clave)          # fuera de la transacción: scrypt es lento a propósito

    def hacer(c):
        try:
            return identidad.crear_usuario(c, n.id, n.nombre, n.rol, salt, h)
        except identidad.Fallo as f:
            raise _http(f)
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/usuarios", n.model_dump(exclude={"clave"}), hacer)


@router.get("/v1/usuarios/{uid}")
def ver_usuario(uid: str, u: dict = Depends(auth.con_rol("servicio"))):
    try:
        return identidad.datos_publicos(uid)
    except identidad.Fallo as f:
        raise _http(f)


@router.post("/v1/claves/rotacion", status_code=201)
def rotacion(_: Rotacion, idempotency_key: str | None = Header(default=None, max_length=100),
             u: dict = Depends(auth.con_rol("inspector"))):
    identidad.iniciar()
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/claves/rotacion", {},
                                identidad.rotar_claves, codigo_ok=201)


def auditoria(c) -> dict:
    return identidad.auditoria(c)


def al_recibir_evento(c, evento: dict):
    # No tenemos eventos
    pass
