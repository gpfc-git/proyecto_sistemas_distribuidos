"""Comprueba que nuestra máquina habla con la ciudad (e07 · Hacienda P05).

Se lanza dentro de una réplica, que es quien tiene el .env (la clave de servicio no sale de ahí):
  docker compose exec -T api python app/src/07-Agencia-tributaria/operacion/comprobar_ciudad.py

Sin opciones solo lee: token de servicio, salud de Pagos, Notificaciones y Banco, y HACIENDA_IBAN.
  --abrir-cuenta   abre la cuenta de Hacienda en el Banco (POST /v1/cuentas) y enseña el IBAN para el .env.
                   Siempre con la misma Idempotency-Key: repetirlo devuelve la misma cuenta.
  --declaracion    presenta una declaración de prueba y espera a que se resuelva. Necesita un ciudadano:
                   -e CIUDADANO=... -e CIUDADANO_CLAVE=... -e CIUDADANO_IBAN=... en el docker compose exec.
Solo hace llamadas del contrato y una vez cada una (reglas de juego, punto 3).
"""
import argparse
import base64
import json
import os
import sys
import time
import uuid

import httpx

sys.path.insert(0, os.getcwd())
from app import config  # noqa: E402

API = "http://127.0.0.1:8000"          # esta misma réplica
fallos = 0


def paso(nombre, ok, detalle=""):
    global fallos
    fallos += 0 if ok else 1
    print(f"[{'OK ' if ok else 'MAL'}] {nombre}{': ' + detalle if detalle else ''}")
    return ok


def pedir_token(usuario, clave):
    """Devuelve (token, descripción). El token es None si Identidad no lo da."""
    try:
        r = httpx.post(f"{config.IDENTIDAD_URL}/v1/tokens", json={"usuario": usuario, "clave": clave}, timeout=5)
    except httpx.HTTPError as e:
        return None, f"Identidad no responde ({type(e).__name__})"
    if r.status_code != 200:
        return None, f"{r.status_code} {r.text[:80]}"
    token = r.json()["token"]
    cuerpo = token.split(".")[1]
    datos = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
    return token, f"sub={datos.get('sub')} rol={datos.get('rol')}"


def cabeceras(token, clave=None):
    c = {"Authorization": f"Bearer {token}"}
    if clave:
        c["Idempotency-Key"] = clave
    return c


def salud(servicio):
    url = config.url_de(servicio)
    if not url:
        return paso(f"{servicio}: URL", False, f"sin URL: define URL_{servicio.upper()} o CIUDAD_JSON en el .env")
    try:
        r = httpx.get(f"{url}/salud/listo", timeout=3)
        return paso(f"{servicio}: /salud/listo", r.status_code == 200, f"{r.status_code} en {url}")
    except httpx.HTTPError as e:
        return paso(f"{servicio}: /salud/listo", False, f"no responde en {url} ({type(e).__name__})")


def abrir_cuenta(token):
    url = config.url_de("banco")
    if not url or not token:
        return paso("abrir la cuenta de Hacienda", False, "hace falta el token de servicio y la URL del Banco")
    r = httpx.post(f"{url}/v1/cuentas", json={"titular": config.SERVICIO_USUARIO}, timeout=5,
                   headers=cabeceras(token, "hacienda-cuenta-de-cobro"))
    if paso("abrir la cuenta de Hacienda", r.status_code in (200, 201), f"{r.status_code} {r.text[:120]}"):
        print(f"      pon en el .env:  HACIENDA_IBAN={r.json().get('iban')}   y recrea las réplicas (desplegar.sh)")


def declaracion_de_prueba():
    usuario, clave, iban = (os.environ.get(v, "") for v in ("CIUDADANO", "CIUDADANO_CLAVE", "CIUDADANO_IBAN"))
    if not (usuario and clave and iban):
        return paso("declaración de prueba", False, "faltan CIUDADANO, CIUDADANO_CLAVE o CIUDADANO_IBAN")
    token, detalle = pedir_token(usuario, clave)
    if not paso(f"token del ciudadano {usuario}", token is not None, detalle):
        return
    r = httpx.post(f"{API}/v1/declaraciones", json={"ejercicio": 2025, "ingresos_cent": 3_000_000, "iban": iban},
                   headers=cabeceras(token, f"comprobacion-{uuid.uuid4().hex}"), timeout=5)
    if not paso("POST /v1/declaraciones", r.status_code == 202, f"{r.status_code} {r.text[:120]}"):
        return
    id_declaracion = r.json()["id"]
    for _ in range(30):                 # la cola calcula cada 0,5 s y el cobro va en otro hilo
        time.sleep(1)
        d = httpx.get(f"{API}/v1/declaraciones/{id_declaracion}", headers=cabeceras(token), timeout=5).json()
        if d.get("estado") == "resuelta" and d.get("cobro_estado") != "pendiente":
            break
    paso("declaración resuelta", d.get("estado") == "resuelta",
         f"id={id_declaracion} resultado={d.get('resultado')} importe_cent={d.get('importe_cent')}")
    cobro = d.get("cobro_estado")
    paso("cobro", cobro in ("completado", None), {
        "completado": "cobrado por Pagos",
        None: "no hay nada que cobrar",
        "pendiente": "sigue pendiente a los 30 s: Pagos no responde, falta HACIENDA_IBAN o el Banco aún no nos ha "
                     "mandado un movimiento con ese IBAN a nombre del ciudadano",
        "rechazado": "Pagos lo ha rechazado (sin saldo o IBAN sin verificar)"}.get(cobro, str(cobro)))


def main():
    opciones = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    opciones.add_argument("--abrir-cuenta", action="store_true")
    opciones.add_argument("--declaracion", action="store_true")
    args = opciones.parse_args()

    print(f"Identidad: {config.IDENTIDAD_URL}")
    token, detalle = pedir_token(config.SERVICIO_USUARIO, config.SERVICIO_CLAVE)
    paso(f"token de servicio ({config.SERVICIO_USUARIO})", token is not None, detalle)
    for servicio in ("pagos", "notificaciones", "banco"):
        salud(servicio)
    iban = os.environ.get("HACIENDA_IBAN", "")
    paso("HACIENDA_IBAN", bool(iban), iban or "vacío: sin él ningún cobro sale (--abrir-cuenta lo consigue)")
    if args.abrir_cuenta:
        abrir_cuenta(token)
    if args.declaracion:
        declaracion_de_prueba()
    print("TODO BIEN" if not fallos else f"{fallos} comprobaciones fallan")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
