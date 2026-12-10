"""E03 · El servicio arranca con NUESTRO dominio a través de arranque.py. Compartido por los dos: mantenerlo en verde."""
import importlib
import os
import subprocess
import sys
import tempfile

PAQUETE = "app.src.03-Pasarela-de-pagos"


def test_arranque_carga_nuestro_dominio():
    """Proceso aparte: en este, conftest ya importó app.main con el dominio de ejemplo."""
    codigo = (
        "import importlib\n"
        "from fastapi.testclient import TestClient\n"
        f"m = importlib.import_module('{PAQUETE}.arranque')\n"
        "with TestClient(m.app) as c:\n"
        "    info = c.get('/info').json()\n"
        "    assert c.get('/salud/listo').status_code == 200\n"
        "    assert 'banco' in info['dependencias'], info\n"
        "    assert '/v1/pagos' in c.get('/openapi.json').json()['paths']\n"
    )
    entorno = os.environ | {"DB_RUTA": os.path.join(tempfile.mkdtemp(), "e03.db"), "SERVICIO": "pagos"}
    r = subprocess.run([sys.executable, "-c", codigo], env=entorno, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]


def test_esquema_se_crea():
    apoyo = importlib.import_module(f"{PAQUETE}.pruebas.apoyo")
    with apoyo.crear_cliente() as cli:
        assert cli.get("/openapi.json").status_code == 200
