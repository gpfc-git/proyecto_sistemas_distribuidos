"""Política de destinos y transporte autenticado de P08."""

import os
import threading
import time
import uuid

import httpx

from app import config
from app.comun import cliente
from app.comun.registro import id_peticion


DESTINOS_CIUDAD = ("hospital", "notificaciones")
_token = {"base": None, "valor": None, "hasta": 0.0}
_cerrojo = threading.Lock()


def _es_base(base: str, esquemas: tuple[str, ...]) -> bool:
    if not isinstance(base, str):
        return False
    esquema, _, autoridad = base.partition("://")
    if esquema not in esquemas or any(c in autoridad for c in "/\\@?#"):
        return False
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in autoridad):
        return False
    try:
        url = httpx.URL(base)
    except httpx.InvalidURL:
        return False
    return bool(url.host)


def _identidad_autorizada(base: str) -> bool:
    publicada = config.CIUDAD.get("identidad", "")
    return (_es_base(publicada, ("https",)) and _es_base(base, ("https",))
            and httpx.URL(base).netloc == httpx.URL(publicada).netloc)


def identidad_protegida() -> bool:
    return _identidad_autorizada(config.IDENTIDAD_URL)


def destino_autorizado(destino: str, base: str) -> bool:
    if destino not in DESTINOS_CIUDAD:
        return False
    publicada = config.CIUDAD.get(destino, "")
    if not _es_base(publicada, ("http", "https")):
        return False
    return base == publicada or (
        publicada.startswith("http://") and base == f"https://{publicada.removeprefix('http://')}"
    )


def avisos_hospital_habilitados() -> bool:
    """Habilitación explícita del aviso P06, independiente de la consulta de camas."""
    return os.environ.get("P08_AVISOS_HOSPITAL") == "1"


def validar_salida_web() -> None:
    """Detecta errores de configuración antes de arrancar el outbox."""
    if not identidad_protegida():
        raise RuntimeError("IDENTIDAD_URL debe usar HTTPS con el host y puerto de identidad en ciudad.json")
    for destino in DESTINOS_CIUDAD:
        base = config.url_de(destino)
        if base and not destino_autorizado(destino, base):
            raise RuntimeError(f"URL_{destino.upper()} debe respetar el transporte de ciudad.json o estar vacía")


def _peticion(metodo: str, url: str, **kwargs) -> httpx.Response:
    return httpx.request(metodo, url, timeout=2, verify=True, trust_env=False,
                         follow_redirects=False, **kwargs)


def consultar_jwks() -> httpx.Response:
    base = config.IDENTIDAD_URL
    if not _identidad_autorizada(base):
        raise ValueError("Identidad fuera del destino HTTPS autorizado")
    return _peticion("GET", f"{base}/.well-known/jwks.json")


def token_servicio() -> str:
    base = config.IDENTIDAD_URL
    if not _identidad_autorizada(base):
        raise ValueError("Identidad fuera del destino HTTPS autorizado")
    with _cerrojo:
        if _token["base"] == base and _token["valor"] and time.time() < _token["hasta"] - 60:
            return _token["valor"]
        respuesta = _peticion("POST", f"{base}/v1/tokens",
                              json={"usuario": config.SERVICIO_USUARIO, "clave": config.SERVICIO_CLAVE})
        respuesta.raise_for_status()
        datos = respuesta.json()
        _token.update(base=base, valor=datos["token"], hasta=time.time() + datos.get("expira_en", 900))
        return _token["valor"]


def llamar(servicio: str, metodo: str, ruta: str, *, json=None, clave: str | None = None) -> httpx.Response:
    """Un intento autenticado. La cola o el outbox programan sus propios reintentos."""
    base = config.url_de(servicio)
    if not destino_autorizado(servicio, base):
        raise ValueError("Destino fuera del transporte autorizado")

    circuito = cliente.circuito(servicio)
    circuito.permitir()
    token = token_servicio()
    cabeceras = {"Authorization": f"Bearer {token}", "X-Request-Id": id_peticion() or uuid.uuid4().hex}
    if clave:
        cabeceras["Idempotency-Key"] = clave
    try:
        respuesta = _peticion(metodo, base + ruta, json=json, headers=cabeceras)
        if respuesta.status_code >= 500 or respuesta.status_code == 429:
            raise httpx.HTTPStatusError("servidor", request=respuesta.request, response=respuesta)
    except httpx.HTTPError:
        circuito.fallo()
        raise
    if respuesta.status_code == 401:
        with _cerrojo:
            if _token["valor"] == token:
                _token["valor"] = None
    circuito.exito()
    return respuesta
