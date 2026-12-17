"""Prueba de caos del Banco (R5): matamos una réplica en plena carga, con Hacienda y Notificaciones caídas.

Son procesos de verdad: dos réplicas del servicio sobre la misma base y la identidad falsa. El cliente hace lo
que haría Pagos: si una réplica no contesta, repite la MISMA petición, con la misma clave, en la otra."""
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

TRANSFERENCIAS = 80
IMPORTE = 100


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def esperar(url):
    for _ in range(150):
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    pytest.fail(f"no arranca: {url}")


@pytest.fixture
def ciudad(tmp_path):
    """Devuelve (identidad, [réplicas], arrancar, procesos) y lo para todo al acabar."""
    identidad, *puertos = (puerto_libre() for _ in range(3))
    nadie = f"http://127.0.0.1:{puerto_libre()}"          # aquí no escucha nadie: dependencia caída
    entorno = os.environ | {
        "SERVICIO": "banco", "PAREJA": "P04", "DOMINIO_CARPETA": "04-Banco", "DB_RUTA": str(tmp_path / "banco.db"),
        "IDENTIDAD_URL": f"http://127.0.0.1:{identidad}", "SERVICIO_USUARIO": "servicio-banco", "SERVICIO_CLAVE": "dev",
        "CIUDAD_JSON": "", "URL_HACIENDA": nadie, "URL_NOTIFICACIONES": nadie, "LIMITE_RPS": "1000"}
    procesos = {}

    def arrancar(modulo, puerto):
        with open(tmp_path / f"{puerto}.log", "ab") as registro:
            procesos[puerto] = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", modulo, "--host", "127.0.0.1", "--port", str(puerto)],
                env=entorno, stdout=registro, stderr=registro)
        esperar(f"http://127.0.0.1:{puerto}/salud/listo")

    try:
        arrancar("dev.identidad_falsa:app", identidad)
        for puerto in puertos:
            arrancar("app.main:app", puerto)
        yield identidad, puertos, arrancar, procesos
    finally:
        for p in procesos.values():
            p.kill()
            p.wait()


def test_matar_una_replica_en_plena_carga_no_descuadra_el_dinero(ciudad, tmp_path):
    identidad, replicas, arrancar, procesos = ciudad

    def cab(usuario):
        r = httpx.post(f"http://127.0.0.1:{identidad}/v1/tokens", json={"usuario": usuario, "clave": "dev"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    servicio, ana, inspector = cab("servicio-registro"), cab("ana"), cab("inspector")
    reintentos = []

    def post(ruta, cuerpo, quien, primera=0):
        cabeceras = quien | {"Idempotency-Key": uuid.uuid4().hex}
        for intento in range(10):
            puerto = replicas[(primera + intento) % 2]
            try:
                return httpx.post(f"http://127.0.0.1:{puerto}{ruta}", json=cuerpo, headers=cabeceras, timeout=10)
            except httpx.TransportError:
                reintentos.append(puerto)
                time.sleep(0.05)
        pytest.fail("ninguna réplica contesta")

    origen = post("/v1/cuentas", {"titular": "ana"}, servicio).json()["iban"]
    destino = post("/v1/cuentas", {"titular": "luis"}, servicio).json()["iban"]
    total = TRANSFERENCIAS * IMPORTE
    assert post("/v1/depositos", {"iban": origen, "importe_cent": total}, servicio).status_code == 201

    hechas, mitad = [], threading.Event()

    def transferir(n):
        r = post("/v1/transferencias", {"origen": origen, "destino": destino, "importe_cent": IMPORTE}, ana, primera=n)
        hechas.append(r.status_code)
        if len(hechas) >= TRANSFERENCIAS // 4:
            mitad.set()

    with ThreadPoolExecutor(8) as hilos:
        tareas = [hilos.submit(transferir, n) for n in range(TRANSFERENCIAS)]
        assert mitad.wait(60)
        procesos[replicas[0]].kill()                       # el golpe, con transferencias en marcha
        antes_del_golpe = len(hechas)
        for t in tareas:
            t.result()

    assert antes_del_golpe < TRANSFERENCIAS and reintentos, "la réplica tiene que caer a mitad de la carga"
    assert hechas == [201] * TRANSFERENCIAS                # el cliente no ha perdido ninguna

    viva = f"http://127.0.0.1:{replicas[1]}"
    auditoria = httpx.get(f"{viva}/v1/auditoria", headers=inspector).json()
    assert auditoria["transferencias"] == TRANSFERENCIAS   # ni una de más por los reintentos
    assert auditoria["suma_saldos_cent"] == auditoria["total_depositado_cent"] == total
    assert auditoria["saldos_negativos"] == 0
    assert httpx.get(f"{viva}/v1/analitica", headers=inspector).json()["cuadra"] is True

    # Hacienda está caída: sus eventos esperan en el outbox, uno del depósito y dos por transferencia.
    with sqlite3.connect(tmp_path / "banco.db") as c:
        assert c.execute("SELECT COUNT(*), SUM(enviado) FROM outbox").fetchone() == (1 + 2 * TRANSFERENCIAS, 0)

    procesos[replicas[0]].wait()
    arrancar("app.main:app", replicas[0])                  # la réplica vuelve y ve el mismo dinero
    vuelta = httpx.get(f"http://127.0.0.1:{replicas[0]}/v1/auditoria", headers=inspector).json()
    assert vuelta == auditoria
