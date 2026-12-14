"""Validación de los destinos autenticados que configura P08."""

import httpx

from app import config


def es_https(base: str) -> bool:
    try:
        url = httpx.URL(base)
    except httpx.InvalidURL:
        return False
    return bool(url.scheme == "https" and url.host and not url.userinfo
                and not url.query and not url.fragment)


def identidad_protegida() -> bool:
    if es_https(config.IDENTIDAD_URL):
        return True
    # El simulador local solo acepta su clave sintética.
    return config.SERVICIO_CLAVE == "dev" and config.IDENTIDAD_URL in {
        "http://localhost:9000", "http://127.0.0.1:9000", "http://identidad-falsa:9000",
    }


def validar_salida_web() -> None:
    """Comprueba la configuración antes de arrancar el outbox común."""
    if not identidad_protegida():
        raise RuntimeError("IDENTIDAD_URL debe usar HTTPS o el simulador local con clave sintética")
    for destino in ("hospital", "notificaciones"):
        base = config.url_de(destino)
        if base and not es_https(base):
            raise RuntimeError(f"URL_{destino.upper()} debe usar HTTPS o estar vacía")
