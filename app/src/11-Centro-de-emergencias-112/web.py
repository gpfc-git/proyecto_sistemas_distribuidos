"""Punto de entrada ASGI de P08 con el panel montado sobre la aplicación común."""

from contextlib import asynccontextmanager
from os import environ
from pathlib import Path
from threading import Event, Thread

from app import dominio
from app.comun import db
from app.main import app

from . import outbox
from .panel import crear_router_panel, leer_estadisticas
from .transporte import validar_salida_web

if environ.get("DOMINIO_CARPETA", "").strip() != Path(__file__).parent.name:
    raise RuntimeError("Configura DOMINIO_CARPETA=11-Centro-de-emergencias-112 para arrancar P08")

@asynccontextmanager
async def ciclo_p08(aplicacion):
    validar_salida_web()
    db.crear_esquema(dominio.ESQUEMA)
    parar = Event()
    emisor = Thread(target=outbox.ejecutar, args=(parar,), daemon=True, name="outbox-p08")
    emisor.start()
    try:
        yield
    finally:
        parar.set()
        emisor.join()


app.router.lifespan_context = ciclo_p08
app.include_router(crear_router_panel(leer_estadisticas))
