"""Dos pruebas de recuperación de cobertura."""
import threading

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.comun import cliente, db
from tests.test_e08_crear_ingreso import E08, hospital, ingresar


def test_revisa_cobertura_fuera_de_la_transaccion(hospital, monkeypatch):
    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(503))
    id = ingresar(hospital).json()["id"]

    def aseguradora_recuperada(*a, **k):
        # Si seguimos bloqueando SQLite durante la llamada, esta escritura falla.
        with db.transaccion() as c:
            c.execute("SELECT 1")
        return httpx.Response(200, json={"cubierto": True})

    monkeypatch.setattr(cliente, "llamar", aseguradora_recuperada)
    E08.ingresos.revisar_coberturas_pendientes()
    with db.lectura() as c:
        assert c.execute("SELECT cobertura FROM ingresos WHERE id=?", (id,)).fetchone()[0] == "cubierto"
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 1
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


def test_reintento_persistente_y_arranque_del_revisor(hospital, monkeypatch):
    llamadas = []
    def caida(*a, **k):
        llamadas.append(1)
        return httpx.Response(503)

    monkeypatch.setattr(cliente, "llamar", caida)
    id = ingresar(hospital).json()["id"]
    E08.ingresos.revisar_coberturas_pendientes()
    E08.ingresos.revisar_coberturas_pendientes()
    assert len(llamadas) == 2  # ingreso y primera revisión; la siguiente debe esperar
    with db.transaccion() as c:
        assert c.execute("SELECT proximo FROM revisiones_cobertura WHERE ingreso=?", (id,)).fetchone()[0] > 0
        c.execute("UPDATE revisiones_cobertura SET proximo=0")  # simulamos que llegó el turno

    consultada = threading.Event()
    def recuperada(*a, **k):
        consultada.set()
        return httpx.Response(200, json={"cubierto": False})

    monkeypatch.setattr(cliente, "llamar", recuperada)
    monkeypatch.setattr(config, "SERVICIO", "hospital")
    monkeypatch.setattr(E08.ingresos, "INTERVALO_REVISION", 0.02)
    app = FastAPI()
    app.include_router(E08.router)
    with TestClient(app):
        assert consultada.wait(2)
    # Salir del contexto espera al hilo: ya no escribe después del cierre.
    with db.lectura() as c:
        assert c.execute("SELECT cobertura FROM ingresos WHERE id=?", (id,)).fetchone()[0] == "no_cubierto"
        assert c.execute("SELECT COUNT(*) FROM revisiones_cobertura").fetchone()[0] == 0
        assert E08.ingresos.auditoria(c)["camas_ocupadas"] == 1
