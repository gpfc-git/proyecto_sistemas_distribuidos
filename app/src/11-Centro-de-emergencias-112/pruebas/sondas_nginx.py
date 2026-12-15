"""Registra sondas aisladas y las correlaciona con los intentos upstream de nginx."""

import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path


def interpretar(texto):
    estados = re.findall(r"HTTP/\d(?:\.\d)?\s+([1-5]\d\d)\b", texto)
    rid = re.search(r"^\s*X-Request-Id:\s*([0-9a-f]{32})\s*$", texto, re.I | re.M)
    return int(estados[-1]) if estados else 0, rid[1] if rid else None


def anotar(archivo, dato):
    with archivo.open("a") as salida:
        salida.write(json.dumps(dato) + "\n")


def medir(archivo, contexto, lb, fase, ruta):
    inicio = time.monotonic()
    try:
        resultado = subprocess.run(
            ["docker", "--context", contexto, "exec", lb, "wget", "-T", "5", "-S", "-O", "/dev/null",
             f"http://127.0.0.1/{ruta}"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=7, check=False,
        )
        estado, rid = interpretar(resultado.stdout)
        if resultado.returncode and estado < 400:
            estado = 0
    except subprocess.TimeoutExpired:
        estado, rid = 0, None
    fin = time.monotonic()
    anotar(archivo, {"fase": fase, "ruta": ruta, "fin": fin, "ms": round((fin - inicio) * 1000, 1),
                    "estado": estado, "id": rid})
    print(f"{estado:03d}")


def resumen(archivo, registro):
    muestras = [json.loads(linea) for linea in archivo.read_text().splitlines()]
    intentos = {}
    for linea in registro.read_text().splitlines():
        try:
            dato = json.loads(linea)
        except ValueError:
            continue
        if isinstance(dato, dict) and "upstream" in dato and "id" in dato:
            intentos[dato["id"]] = {k: dato[k] for k in ("upstream", "estados_upstream", "conexion", "cabecera")}
    sondas = [x | intentos.get(x["id"], {}) for x in muestras if "estado" in x]
    n = Counter(x["estado"] for x in sondas)
    if not sondas:
        raise SystemExit("El ensayo no llegó a emitir sondas.")
    detalle = {
        "total": len(sondas), "200": n[200], "502": n[502], "504": n[504],
        "otros": len(sondas) - n[200] - n[502] - n[504],
        "max_ms": max(x["ms"] for x in sondas),
        "200_fuera_de_5s": sum(x["estado"] == 200 and x["ms"] > 5000 for x in sondas),
        "recuperacion_ms": None,
    }
    marcas = [x["fin"] for x in muestras if x["fase"] == "inicio_rotacion"]
    estables = [x["fin"] for x in muestras if x["fase"] == "rotacion_estable"]
    if marcas and estables:
        detalle["recuperacion_ms"] = round((estables[0] - marcas[0]) * 1000, 1)
    por_fase = {}
    for fase in dict.fromkeys(x["fase"] for x in sondas):
        bloque = [x for x in sondas if x["fase"] == fase]
        por_fase[fase] = dict(Counter(x["estado"] for x in bloque))
    archivo.with_name("resultado-ha.json").write_text(json.dumps(
        {"resumen": detalle, "por_fase": por_fase, "sondas": sondas}, indent=2,
    ))
    print("Resumen HA:", json.dumps(detalle))
    return detalle["200_fuera_de_5s"] == 0


if __name__ == "__main__":
    accion, ruta, *args = sys.argv[1:]
    archivo = Path(ruta)
    if accion == "medir":
        medir(archivo, *args)
    elif accion == "marca":
        anotar(archivo, {"fase": args[0], "fin": time.monotonic()})
    elif accion == "resumen":
        sys.exit(0 if resumen(archivo, Path(args[0])) else 1)
    else:
        sys.exit("Acción de sondeo desconocida")
