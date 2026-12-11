"""Prueba de caos de Hacienda (hito R5): levanta identidad falsa, pagos falso y Hacienda, mete carga,
tira Pagos a mitad, espera a que salte la alerta, vuelve a levantar Pagos y comprueba que se cobra todo
una sola vez. Uso, desde la raíz del repo: python app/src/07-Agencia-tributaria/caos_pagos.py"""
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

RAIZ = pathlib.Path(__file__).parents[3]
PAGOS_FALSO = "app/src/07-Agencia-tributaria/pagos_falso.py"
CARPETA = tempfile.mkdtemp()
HACIENDA = "http://127.0.0.1:8000"
CARGA = 100

ENTORNO = os.environ | {
    "SERVICIO": "hacienda", "DOMINIO_CARPETA": "07-Agencia-tributaria", "DB_RUTA": f"{CARPETA}/hacienda.db",
    "IDENTIDAD_URL": "http://127.0.0.1:9000", "URL_PAGOS": "http://127.0.0.1:9001",
    "HACIENDA_IBAN": "ES99HACIENDA", "LIMITE_RPS": "1000", "PAGOS_DB": f"{CARPETA}/pagos.db",
}


def lanzar(*orden, salida=subprocess.DEVNULL):
    return subprocess.Popen([sys.executable, *orden], cwd=RAIZ, env=ENTORNO, stdout=salida, stderr=salida)


def esperar_listo(url):
    for _ in range(50):
        try:
            if httpx.get(f"{url}/salud/listo").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    sys.exit(f"{url} no arranca")


def token(usuario):
    return httpx.post("http://127.0.0.1:9000/v1/tokens", json={"usuario": usuario, "clave": "dev"}).json()["token"]


def estado(inspector):
    auditoria = httpx.get(f"{HACIENDA}/v1/auditoria", headers={"Authorization": f"Bearer {inspector}"}).json()
    alerta = httpx.get(f"{HACIENDA}/v1/alertas", headers={"Authorization": f"Bearer {inspector}"}).json()
    print(f"  declaraciones={auditoria['declaraciones']} en_cola={auditoria['en_cola']} "
          f"pendientes={auditoria['cobros_pendientes']} cobrados={auditoria['cobros_completados']} "
          f"atascados={alerta['cobros_atascados']} alerta={'ACTIVA' if alerta['activa'] else 'no'}")
    return auditoria, alerta


def esperar(inspector, condicion, plazo):
    fin = time.time() + plazo
    while time.time() < fin:
        auditoria, alerta = estado(inspector)
        if condicion(auditoria, alerta):
            return auditoria
        time.sleep(2)
    sys.exit("FALLO: se ha pasado el plazo")


def main():
    registro = open(f"{CARPETA}/hacienda.log", "w")
    procesos = [lanzar("dev/identidad_falsa.py"), lanzar(PAGOS_FALSO),
                lanzar("-m", "uvicorn", "app.main:app", "--port", "8000", salida=registro)]
    ok = False
    try:
        for url in ("http://127.0.0.1:9000", "http://127.0.0.1:9001", HACIENDA):
            esperar_listo(url)
        ciudadano = {"Authorization": f"Bearer {token('caos')}"}
        inspector = token("inspector-caos")
        # hacienda solo acepta un iban que el banco le haya mandado a tu nombre
        movimiento = {"id": uuid.uuid4().hex, "tipo": "movimiento.registrado", "origen": "banco",
                      "fecha": "2025-06-01T10:00:00Z",
                      "datos": {"iban": "ES-caos", "importe_cent": 100, "tipo": "deposito", "titular": "caos"}}
        httpx.post(f"{HACIENDA}/v1/eventos", json=movimiento,
                   headers={"Authorization": f"Bearer {token('servicio-banco')}"}).raise_for_status()

        print(f"1. carga de {CARGA} declaraciones; a mitad se tira Pagos")
        for i in range(CARGA):
            if i == CARGA // 2:
                procesos[1].terminate()
                print("   Pagos tirado")
            r = httpx.post(f"{HACIENDA}/v1/declaraciones", json={"ejercicio": 2025, "ingresos_cent": 3_000_000,
                           "iban": "ES-caos"}, headers=ciudadano | {"Idempotency-Key": uuid.uuid4().hex})
            assert r.status_code == 202, r.text

        print("2. Pagos sigue caído: esperando a que salte la alerta")
        esperar(inspector, lambda a, alerta: alerta["activa"], 120)

        print("3. Pagos vuelve: esperando a que se cobre todo")
        procesos[1] = lanzar(PAGOS_FALSO)
        auditoria = esperar(inspector, lambda a, alerta: a["cobros_pendientes"] == 0 and not alerta["activa"], 240)

        resumen = httpx.get("http://127.0.0.1:9001/resumen").json()
        print(f"4. pagos hechos en Pagos: {resumen['pagos']} (llamadas recibidas: {resumen['llamadas']})")
        ok = (auditoria["declaraciones"] == CARGA and auditoria["cobros_completados"] == CARGA
              and resumen["pagos"] == CARGA)
        print("OK: ningún cobro perdido ni repetido" if ok else "FALLO: no cuadran los cobros")
    finally:
        for proceso in procesos:
            proceso.terminate()
        registro.close()
    print("\nlo que dejó la alerta en el registro de Hacienda:")
    for linea in open(f"{CARPETA}/hacienda.log"):
        if '"alerta": "cobros_atascados"' in linea:
            print(" ", linea.strip())
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
