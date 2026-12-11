"""Punto de entrada ASGI de P08 con el panel montado sobre la aplicación común."""

from os import environ
from pathlib import Path

from app.main import app

from .panel import crear_router_panel, leer_estadisticas

if environ.get("DOMINIO_CARPETA", "").strip() != Path(__file__).parent.name:
    raise RuntimeError("Configura DOMINIO_CARPETA=11-Centro-de-emergencias-112 para arrancar P08")

app.include_router(crear_router_panel(leer_estadisticas))
