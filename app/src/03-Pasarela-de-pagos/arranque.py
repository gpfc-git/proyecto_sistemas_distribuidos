"""Starts the common server with OUR domain, without touching anything shared.

app/main.py does `from app import dominio`. If `app.dominio` is already set, Python uses it,
so we point it at our package before importing app.main. When issue #5 (DOMINIO_CARPETA) is
merged, this file can go.

Docker:  uvicorn app.src.03-Pasarela-de-pagos.arranque:app   (see compose.pagos.yaml)
Local:   python -m uvicorn app.src.03-Pasarela-de-pagos.arranque:app --port 8000
"""
import importlib

import app as paquete

paquete.dominio = importlib.import_module(f"{__package__}.core.dominio")

from app.main import app  # noqa: E402  (must come after the line above)

from .saga import motor  # noqa: E402

# The saga worker runs in every process, next to the outbox thread (see DESIGN.md).
motor.arrancar_worker()
