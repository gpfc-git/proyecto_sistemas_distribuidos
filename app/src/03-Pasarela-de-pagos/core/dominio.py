"""Punto de entrada que espera app/main.py (router, ESQUEMA, DEPENDENCIAS, auditoria, al_recibir_evento).

Solo pegamento: cada pieza vive en su propio fichero para que nunca editéis el mismo.
CONGELADO, como core/modelo.py.
"""
from ..api import informes, rutas
from . import modelo

router = rutas.router
ESQUEMA = modelo.ESQUEMA

# Servicios a los que llamamos. Salen en /info y /salud/listo (estado del circuit breaker).
DEPENDENCIAS = ["identidad", "banco", "notificaciones"]


def auditoria(c) -> dict:
    return informes.auditoria(c)


def al_recibir_evento(c, evento: dict) -> None:
    """Nuestra ficha dice que no consumimos eventos. app/main.py ya descarta los ids repetidos."""
