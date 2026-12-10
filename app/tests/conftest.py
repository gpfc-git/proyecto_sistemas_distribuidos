"""Pruebas sin red. Se prepara una BD temporal y un fichero de usuarios semilla ANTES de importar la app."""
import json
import os
import tempfile

_DIR = tempfile.mkdtemp()
os.environ["DB_RUTA"] = os.path.join(_DIR, "prueba.db")
SEMILLA = [
    {"id": "inspector-1", "nombre": "Inspector", "rol": "inspector", "clave": "clave-inspector"},
    {"id": "servicio-banco", "nombre": "Banco", "rol": "servicio", "clave": "clave-banco"},
    {"id": "ana", "nombre": "Ana", "rol": "ciudadano", "clave": "clave-ana"},
]
_ruta = os.path.join(_DIR, "semilla.json")
with open(_ruta, "w", encoding="utf-8") as f:
    json.dump({"usuarios": SEMILLA}, f)
os.environ["USUARIOS_SEMILLA"] = _ruta

import pytest


@pytest.fixture(scope="session")
def esquema():
    from app import identidad
    from app.comun import db
    db.crear_esquema(identidad.ESQUEMA)
    identidad.iniciar()
    return identidad


@pytest.fixture(scope="session")
def cli(esquema):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def cab(cli):
    """cab('inspector-1', 'clave-inspector') → cabeceras con un token real emitido por este servicio."""
    def hacer(usuario, clave, **extra):
        r = cli.post("/v1/tokens", json={"usuario": usuario, "clave": clave})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}", **extra}
    return hacer
