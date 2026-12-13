"""Piezas comunes de las pruebas de la Aseguradora (E10).

app/main.py todavía carga el dominio de ejemplo, así que aquí montamos el router de E10 sobre la misma
aplicación (con sus manejadores de errores, autenticación y límites) y creamos sus tablas."""
import os

os.environ.setdefault("PAGADOR_HILO", "0")      # en las pruebas el pagador se mueve a mano (una_vuelta)
os.environ.setdefault("ALERTAS_HILO", "0")      # y el vigilante de alertas también (comprobar)

import pytest

from app import config
from app.comun import db, proteccion
from app.main import app

from tests.test_e10_esqueleto import cargar_e10

E10 = cargar_e10()
SINIESTROS = E10.siniestros
POLIZAS = E10.polizas

if not getattr(app.state, "e10_montado", False):
    app.include_router(E10.router)
    app.state.e10_montado = True
db.crear_esquema(E10.ESQUEMA)


def _obtener_de_prueba(c, poliza_id):
    """Mientras Iván no tenga polizas.obtener(), leemos la tabla directamente."""
    f = c.execute("SELECT * FROM polizas WHERE id=?", (poliza_id,)).fetchone()
    return dict(f) if f else None


try:
    with db.lectura() as _c:
        POLIZAS.obtener(_c, "comprobar")
except NotImplementedError:
    POLIZAS.obtener = _obtener_de_prueba


def poliza(pid, titular="ana", plan="completo"):
    """Mete una póliza de prueba (datos sintéticos). Por defecto «completo» (ingreso sin copago), para que
    las pruebas que no van del copago paguen el importe tal cual; las del copago eligen el plan."""
    with db.transaccion() as c:
        c.execute("INSERT OR IGNORE INTO polizas (id, titular, plan, iban) VALUES (?,?,?,?)",
                  (pid, titular, plan, "ES0000000000000000000000"))
    return pid


def contar(ingreso):
    with db.lectura() as c:
        return c.execute("SELECT COUNT(*) FROM siniestros WHERE ingreso=?", (ingreso,)).fetchone()[0]


@pytest.fixture(autouse=True)
def cubeta_por_prueba(monkeypatch):
    """Cada prueba empieza con el cupo de peticiones lleno (mismo LIMITE_RPS que en producción).
    Si no, todas las pruebas que hablan como servicio-hospital gastan la misma cubeta y, en una máquina
    rápida (la CI), las últimas reciben 429 sin que el código tenga nada que ver."""
    monkeypatch.setattr(proteccion, "CUBETA", proteccion.Cubeta(config.LIMITE_RPS))
