"""Arranca el servidor común con NUESTRO dominio, sin tocar nada compartido.

app/main.py hace `from app import dominio`. Si `app.dominio` ya está asignado, Python lo usa,
así que lo apuntamos a nuestro paquete antes de importar app.main. Cuando se fusione la
issue #5 (DOMINIO_CARPETA), este fichero sobra.

Docker:  uvicorn app.src.03-Pasarela-de-pagos.arranque:app   (ver compose.pagos.yaml)
Local:   python -m uvicorn app.src.03-Pasarela-de-pagos.arranque:app --port 8000
"""
import importlib

import app as paquete

paquete.dominio = importlib.import_module(f"{__package__}.core.dominio")

from app.main import app  # noqa: E402  (debe ir después de la línea de arriba)

from .saga import motor  # noqa: E402

# El worker de la saga corre en cada proceso, junto al hilo del outbox (ver DESIGN.md).
motor.arrancar_worker()
