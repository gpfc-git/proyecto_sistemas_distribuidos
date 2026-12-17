"""Avisos con el helper real de Kevin, sin red ni hilos."""
import importlib

from tests.test_e08_crear_ingreso import E08, hospital, ingresar
from tests.test_e08_alta import alta


def test_avisos_conservan_claves_al_repetir_y_no_avisan_errores(hospital, monkeypatch):
    notificar = importlib.import_module(E08.__package__ + ".notificar")
    llamadas = []
    monkeypatch.setattr(notificar, "_en_segundo_plano", lambda *args: llamadas.append(args))
    primera = ingresar(hospital)
    ingreso = primera.json()["id"]
    repetida = ingresar(hospital)
    assert repetida.json() == primera.json()
    assert repetida.headers["Idempotent-Replayed"] == "true"
    assert len(llamadas) == 2 and llamadas[0] == llamadas[1]
    assert llamadas[0][0] == "p0"
    assert llamadas[0][2] == f"hospital-{ingreso}-ingreso"
    assert ingresar(hospital, clave="conflicto").status_code == 409
    assert len(llamadas) == 2
    assert alta(hospital, ingreso).status_code == 201
    assert alta(hospital, ingreso).status_code == 201
    assert llamadas[2] == llamadas[3]
    assert llamadas[2][2] == f"hospital-{ingreso}-alta"
    assert alta(hospital, "ausente", "ausente").status_code == 404
    assert len(llamadas) == 4


def test_fallo_al_iniciar_aviso_no_rompe_ingreso_ni_alta(hospital, monkeypatch):
    notificar = importlib.import_module(E08.__package__ + ".notificar")

    def fallo(*args):
        raise RuntimeError("no se pudo iniciar el hilo")

    monkeypatch.setattr(notificar, "_en_segundo_plano", fallo)
    ingreso = ingresar(hospital)
    assert ingreso.status_code == 201
    assert ingresar(hospital).json() == ingreso.json()
    respuesta = alta(hospital, ingreso.json()["id"])
    assert respuesta.status_code == 201 and respuesta.json()["estado"] == "alta"
    assert alta(hospital, ingreso.json()["id"]).json() == respuesta.json()
