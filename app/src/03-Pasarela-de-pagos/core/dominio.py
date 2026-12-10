"""Entry point that app/main.py expects (router, ESQUEMA, DEPENDENCIAS, auditoria, al_recibir_evento).

Glue only: every piece lives in its own file so the two of you never edit the same one.
FROZEN, like core/modelo.py.
"""
from ..api import informes, rutas
from . import modelo

router = rutas.router
ESQUEMA = modelo.ESQUEMA

# Services we call. They show up in /info and /salud/listo (circuit breaker state).
DEPENDENCIAS = ["identidad", "banco", "notificaciones"]


def auditoria(c) -> dict:
    return informes.auditoria(c)


def al_recibir_evento(c, evento: dict) -> None:
    """Our fiche says we consume no events. Repeated ids are already dropped by app/main.py."""
