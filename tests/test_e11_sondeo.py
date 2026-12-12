"""Coordina los sondeos comunes con el alcance de los mocks E11."""
from functools import wraps
from threading import RLock

import pytest

from app.comun import eventos

CERROJO = RLock()


def pytest_configure(config):
    # Se instala durante la colección, antes de que arranque el TestClient común.
    enviar = eventos._enviar_pendientes

    @wraps(enviar)
    def enviar_coordinado():
        with CERROJO:
            return enviar()

    parche = pytest.MonkeyPatch()
    parche.setattr(eventos, "_enviar_pendientes", enviar_coordinado)
    config.add_cleanup(parche.undo)
