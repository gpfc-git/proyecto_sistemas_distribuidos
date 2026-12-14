"""Validación de los destinos autenticados que configura P08."""

import httpx

from app import config


DESTINOS_CIUDAD = ("hospital", "notificaciones")


def _es_base(base: str, esquemas: tuple[str, ...]) -> bool:
    if not isinstance(base, str):
        return False
    esquema, _, autoridad = base.partition("://")
    if esquema not in esquemas or any(c in autoridad for c in "/\\@?#"):
        return False
    try:
        url = httpx.URL(base)
    except httpx.InvalidURL:
        return False
    return bool(url.host)


def identidad_protegida() -> bool:
    return _es_base(config.IDENTIDAD_URL, ("https",))


def destino_autorizado(destino: str, base: str) -> bool:
    if destino not in DESTINOS_CIUDAD:
        return False
    publicada = config.CIUDAD.get(destino, "")
    if not _es_base(publicada, ("http", "https")):
        return False
    # Solo puede cambiar el esquema de la URL publicada, nunca su autoridad.
    autoridad = publicada.split("://", 1)[1]
    return base in (f"http://{autoridad}", f"https://{autoridad}")


def validar_salida_web() -> None:
    """Detecta errores de configuración antes de arrancar el outbox."""
    if not identidad_protegida():
        raise RuntimeError("IDENTIDAD_URL debe usar HTTPS")
    for destino in DESTINOS_CIUDAD:
        base = config.url_de(destino)
        if base and not destino_autorizado(destino, base):
            raise RuntimeError(f"URL_{destino.upper()} debe coincidir con ciudad.json o estar vacía")
