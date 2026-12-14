"""Verificación local de JWT para P08 con JWKS de Identidad."""

import threading
from time import time

import jwt
from fastapi import Header, HTTPException

from .transporte import consultar_jwks

_cache = {"claves": {}, "hasta": 0.0}
_cerrojo = threading.Lock()
TTL = 600


def _cargar_jwks(forzar=False):
    with _cerrojo:
        if not forzar and time() < _cache["hasta"] and _cache["claves"]:
            return _cache["claves"]
        try:
            respuesta = consultar_jwks()
            respuesta.raise_for_status()
            claves = {k["kid"]: jwt.algorithms.RSAAlgorithm.from_jwk(k) for k in respuesta.json()["keys"]}
            _cache.update(claves=claves, hasta=time() + TTL)
        except Exception:
            # Conserva las claves conocidas y acorta el plazo hasta el próximo intento.
            _cache["hasta"] = time() + 30
        return _cache["claves"]


def verificar(token: str) -> dict:
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.PyJWTError:
        raise HTTPException(401, {"error": "token_no_valido", "detalle": "cabecera ilegible"})
    claves = _cargar_jwks()
    if kid not in claves:
        claves = _cargar_jwks(forzar=True)
    if kid not in claves:
        raise HTTPException(401, {"error": "token_no_valido", "detalle": "clave desconocida"})
    try:
        return jwt.decode(token, claves[kid], algorithms=["RS256"], options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, {"error": "token_caducado", "detalle": "pide otro a Identidad"})
    except jwt.PyJWTError as error:
        raise HTTPException(401, {"error": "token_no_valido", "detalle": str(error)})


def usuario_actual_comun(authorization: str = Header(default="")) -> dict:
    """Conserva el tratamiento de la cabecera de auditoría y eventos."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, {"error": "sin_token", "detalle": "falta Authorization: Bearer <token>"})
    return verificar(authorization[7:])
