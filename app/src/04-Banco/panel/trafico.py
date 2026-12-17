import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

SERVIDORES = {"banco-lb-1": "EVO", "banco-respaldo-lb-1": "Respaldo"}
CATEGORIAS = ("panel", "health", "info", "reads", "writes", "other")
SONDAS = (b"/info", b"/metricas", b"/salud/listo", b"/salud/vivo")
MESES = b"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
ACCESO = re.compile(
    rb'^\S+ \S+ \S+ \[([^\]]{26})\] "([^"]*)" ([1-5][0-9]{2}) (?:[0-9]+|-) "[^"]*" "([^"]*)"$'
)


def instante(marca):
    mes = MESES.index(marca[3:6]) + 1
    fecha = marca[:3] + f"{mes:02d}".encode() + marca[6:]
    return int(datetime.strptime(fecha.decode("ascii"), "%d/%m/%Y:%H:%M:%S %z").timestamp())


def iso(segundos):
    return datetime.fromtimestamp(segundos, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def categoria(peticion, agente):
    partes = peticion.split(b" ")
    if len(partes) != 3 or not partes[2].startswith(b"HTTP/"):
        return "other"
    metodo, ruta = partes[0], partes[1].partition(b"?")[0]
    if metodo == b"GET" and ruta in SONDAS and agente == b"P04-observador/1.0":
        return "panel"
    if ruta.startswith(b"/salud/"):
        return "health"
    if ruta in (b"/info", b"/metricas"):
        return "info"
    if ruta.startswith(b"/v1/"):
        return {b"GET": "reads", b"POST": "writes"}.get(metodo, "other")
    return "other"


def resumir(lineas, hasta, servidor):
    if servidor not in SERVIDORES.values():
        raise ValueError("Servidor desconocido")
    hasta = int(hasta)
    inicio = hasta - 60
    datos = {
        "server": servidor,
        "from": iso(inicio),
        "until": iso(hasta),
        "total": 0,
        **dict.fromkeys(CATEGORIAS, 0),
        "limited": 0,
        "errors": 0,
    }
    fechas = {}
    for linea in reversed(lineas):
        acceso = ACCESO.fullmatch(linea)
        if not acceso:
            continue
        marca, peticion, codigo, agente = acceso.groups()
        if marca not in fechas:
            try:
                fechas[marca] = instante(marca)
            except (ValueError, OverflowError, OSError):
                continue
        segundo = fechas[marca]
        if segundo < inicio:
            return datos
        if segundo < hasta:
            datos["total"] += 1
            datos[categoria(peticion, agente)] += 1
            datos["limited"] += int(codigo == b"429")
            datos["errors"] += int(codigo.startswith(b"5"))
    return None


def consultar(contenedor):
    servidor = SERVIDORES[contenedor]
    hasta = int(time.time())
    try:
        if servidor == "Respaldo":
            arranque = subprocess.run(
                ["docker", "inspect", "-f", "{{if .State.Running}}{{.State.StartedAt}}{{end}}", contenedor],
                capture_output=True, timeout=3, check=True, text=True,
            ).stdout.strip()
            if not arranque or hasta - datetime.fromisoformat(arranque).timestamp() < 60:
                return None
        salida = subprocess.run(
            ["docker", "logs", "--tail", "4096", contenedor],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=4,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if salida.returncode:
        return None
    return resumir(salida.stdout.splitlines(), hasta, servidor)


def publicar(destino, resumen):
    fd, nombre = tempfile.mkstemp(prefix=".trafico-", dir=destino.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as archivo:
            json.dump(resumen, archivo, separators=(",", ":"), allow_nan=False)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.chmod(nombre, 0o644)
        os.replace(nombre, destino)
    finally:
        Path(nombre).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description="Recuento de accesos al Banco en los últimos 60 segundos completos."
    )
    parser.add_argument("--container", choices=SERVIDORES, required=True)
    parser.add_argument("--output", type=Path, default=Path("/run/p04-trafico/traffic.json"))
    parser.add_argument("--once", action="store_true", help="Actualiza el fichero una vez.")
    parser.add_argument(
        "--stdin", action="store_true", help="Lee accesos de nginx y devuelve sólo el resumen JSON."
    )
    parser.add_argument("--stdout", action="store_true", help="Muestra un único resumen JSON.")
    args = parser.parse_args()
    if args.stdin or args.stdout:
        if args.stdin:
            hasta = int(time.time())
            lineas = deque((linea.rstrip(b"\r\n") for linea in sys.stdin.buffer), maxlen=4096)
            resumen = resumir(lineas, hasta, SERVIDORES[args.container])
        else:
            resumen = consultar(args.container)
        if resumen is None:
            return 1
        print(json.dumps(resumen, separators=(",", ":")))
        return 0
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        inicio = time.monotonic()
        resumen = consultar(args.container)
        if resumen is not None:
            try:
                publicar(args.output, resumen)
            except OSError:
                return 1
        if args.once:
            return int(resumen is None)
        stop.wait(max(0.1, 5 - (time.monotonic() - inicio)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
