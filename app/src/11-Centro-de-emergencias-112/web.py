"""Punto de entrada ASGI de P08 con el panel montado sobre la aplicación común."""

from contextlib import asynccontextmanager
from os import environ
from pathlib import Path

from app.main import app

from .panel import crear_router_panel, leer_estadisticas
from .transporte import validar_salida_web

if environ.get("DOMINIO_CARPETA", "").strip() != Path(__file__).parent.name:
    raise RuntimeError("Configura DOMINIO_CARPETA=11-Centro-de-emergencias-112 para arrancar P08")

_ciclo_comun = app.router.lifespan_context


@asynccontextmanager
async def ciclo_p08(aplicacion):
    validar_salida_web()
    async with _ciclo_comun(aplicacion) as estado:
        yield estado


app.router.lifespan_context = ciclo_p08
app.include_router(crear_router_panel(leer_estadisticas))
