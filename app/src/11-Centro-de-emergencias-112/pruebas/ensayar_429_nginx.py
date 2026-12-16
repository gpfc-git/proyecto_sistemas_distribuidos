"""Valida los 429 de P08 en Docker Desktop y conserva las trazas HTTP y nginx."""
import argparse
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection
from importlib import import_module
import json
from pathlib import Path
import re
import subprocess
import threading
import time
from uuid import uuid4

P08 = "app/src/11-Centro-de-emergencias-112"
SALUD = ("/salud/vivo", "/salud/listo", "/info", "/metricas")
CUERPO_LOCAL = {"error": "demasiadas_peticiones", "detalle": "baja el ritmo"}
CUERPO_CONTROL = {"error": "cuota_sintetica", "detalle": "control de origen upstream"}
NGINX = "nginx:1.27.5-alpine"
PYTHON = "python:3.12-slim"
SALIDA_HTTP = threading.Lock()


def exigir(condicion, mensaje):
    if not condicion:
        raise RuntimeError(mensaje)


def servir():
    import uvicorn
    from starlette.responses import JSONResponse

    app = import_module("app.src.11-Centro-de-emergencias-112.web").app
    liberar = asyncio.Event()
    retenidas = 0

    @app.get("/__ensayo/retener")
    async def retener():
        nonlocal retenidas
        retenidas += 1
        try:
            await asyncio.wait_for(liberar.wait(), 10)
            return {"estado": "liberada"}
        finally:
            retenidas -= 1

    @app.get("/__ensayo/estado")
    async def estado():
        return {"retenidas": retenidas}

    @app.post("/__ensayo/liberar")
    async def abrir():
        liberar.set()
        return {"estado": "abierto"}

    @app.post("/__ensayo/cerrar")
    async def cerrar():
        liberar.clear()
        return {"estado": "cerrado"}

    @app.get("/__ensayo/rapido")
    async def rapido():
        return {"estado": "ok"}

    @app.get("/__ensayo/429")
    async def control_429():
        return JSONResponse(CUERPO_CONTROL, status_code=429, headers={"Retry-After": "7"})

    async def entrada(scope, receive, send):
        if scope["type"] == "http" and scope["query_string"] == b"retener=1":
            scope = {**scope, "path": "/__ensayo/retener"}
        await app(scope, receive, send)

    uvicorn.run(entrada, host="0.0.0.0", port=8000, lifespan="on", access_log=False)


def http(ruta, fase=None, *, destino="nginx", puerto=80, metodo="GET"):
    conexion = HTTPConnection(destino, puerto, timeout=8)
    inicio = time.monotonic()
    try:
        conexion.request(metodo, ruta, headers={"X-Request-Id": "id-del-cliente"})
        respuesta = conexion.getresponse()
        dato = {
            "fase": fase, "ruta": ruta, "estado": respuesta.status,
            "cabeceras": respuesta.getheaders(), "cuerpo": respuesta.read().decode(),
            "ms": round(1000 * (time.monotonic() - inicio), 2),
        }
    finally:
        conexion.close()
    if fase:
        with SALIDA_HTTP:
            print(json.dumps(dato), flush=True)
    return dato


def directo(ruta, metodo="GET", fase=None):
    return http(ruta, fase, destino="127.0.0.1", puerto=8000, metodo=metodo)


def cabeceras(respuesta, nombre):
    return [valor for clave, valor in respuesta["cabeceras"] if clave.lower() == nombre.lower()]


def comprobar(respuesta, estado, cuerpo=None, espera=None):
    exigir(respuesta["estado"] == estado, f"Estado inesperado: {respuesta}")
    ids = cabeceras(respuesta, "X-Request-Id")
    exigir(len(ids) == 1 and re.fullmatch(r"[a-f0-9]{32}", ids[0]), f"ID inválido: {respuesta}")
    if cuerpo is not None:
        exigir(cabeceras(respuesta, "Content-Type") == ["application/json"], str(respuesta))
        exigir(json.loads(respuesta["cuerpo"]) == cuerpo, str(respuesta))
    if espera is not None:
        exigir(cabeceras(respuesta, "Retry-After") == [espera], str(respuesta))


def sondas(fase):
    for ruta in SALUD:
        respuesta = http(ruta, fase)
        comprobar(respuesta, 200)
        cuerpo = json.loads(respuesta["cuerpo"])
        if ruta.startswith("/salud/"):
            exigir(cuerpo["estado"] == ruta.rsplit("/", 1)[1], str(respuesta))
        if ruta == "/info":
            exigir(cuerpo["pareja"] == "P08", str(respuesta))
        if ruta == "/metricas":
            exigir("eventos_pendientes" in cuerpo, str(respuesta))


def ritmo(ruta, fase, hilos, n_por_hilo, durante):
    rechazo = threading.Event()
    fin_control = threading.Event()

    def trafico():
        estados = Counter()
        for _ in range(n_por_hilo):
            respuesta = http(ruta, fase)
            estado = respuesta["estado"]
            estados[estado] += 1
            if estado == 429:
                comprobar(respuesta, 429, CUERPO_LOCAL, "1")
                rechazo.set()
                exigir(fin_control.wait(5), "El control simultáneo no terminó")
            else:
                comprobar(respuesta, 200)
        return estados

    with ThreadPoolExecutor(max_workers=hilos) as grupo:
        tareas = [grupo.submit(trafico) for _ in range(hilos)]
        try:
            exigir(rechazo.wait(8), f"No apareció el 429 de peticiones en {fase}")
            durante()
        finally:
            fin_control.set()
        conteo = sum((tarea.result() for tarea in tareas), Counter())
    exigir(conteo[200] > 0 and conteo[429] > 0, f"Ráfaga sin ambos estados: {conteo}")
    time.sleep(1.05)
    comprobar(http(ruta, f"{fase}_recuperado"), 200)


def conexiones(ruta, fase, cupo, durante):
    exigir(directo("/__ensayo/cerrar", "POST")["estado"] == 200, "No se cerró el control")
    path = f"{ruta}?retener=1"
    with ThreadPoolExecutor(max_workers=cupo) as grupo:
        retenidas = [grupo.submit(http, path, f"{fase}_admitidas") for _ in range(cupo)]
        try:
            limite = time.monotonic() + 1.65
            while time.monotonic() < limite:
                estado = directo("/__ensayo/estado")
                if json.loads(estado["cuerpo"])["retenidas"] == cupo:
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError(f"No se confirmaron {cupo} peticiones simultáneas en el upstream")
            comprobar(http(path, fase), 429, CUERPO_LOCAL, "1")
            durante()
        finally:
            exigir(directo("/__ensayo/liberar", "POST")["estado"] == 200, "No se liberó el control")
        for tarea in retenidas:
            comprobar(tarea.result(), 200, {"estado": "liberada"})
    comprobar(http(path, f"{fase}_recuperado"), 200, {"estado": "liberada"})


def medir():
    for _ in range(60):
        try:
            if directo("/salud/listo")["estado"] == 200 and http("/salud/listo")["estado"] == 200:
                break
        except OSError:
            pass
        time.sleep(0.25)
    else:
        raise RuntimeError("La API y nginx no llegaron a estar listos")

    sondas("salud_base")
    ruta_api = "/v1/__ensayo_cuota"
    for esperado in (404, 404, 429):
        respuesta = http(ruta_api, "cuota_api")
        if esperado == 429:
            comprobar(respuesta, 429, CUERPO_LOCAL, "1")
        else:
            comprobar(respuesta, esperado)

    esperado = directo("/__ensayo/429", fase="control_directo")
    obtenido = http("/__ensayo/429", "control_upstream")
    comprobar(obtenido, 429, CUERPO_CONTROL, "7")
    for nombre in ("Content-Type", "Retry-After"):
        exigir(cabeceras(esperado, nombre) == cabeceras(obtenido, nombre), nombre)
    exigir(esperado["cuerpo"] == obtenido["cuerpo"], "nginx cambió el cuerpo upstream")

    ritmo("/__ensayo/rapido", "peticiones_api", 16, 24, lambda: sondas("salud_con_rafaga_api"))
    conexiones("/__ensayo/retener", "conexiones_api", 50, lambda: sondas("salud_con_conexiones_api"))

    def comprobar_api():
        comprobar(http("/__ensayo/rapido", "api_con_limite_salud"), 200)

    ritmo("/salud/vivo", "peticiones_salud", 6, 24, comprobar_api)
    conexiones("/salud/listo", "conexiones_salud", 10, comprobar_api)
    sondas("salud_final")


def cruzar(evidencia):
    accesos = {}
    errores = []
    for linea in (evidencia / "nginx.log").read_text().splitlines():
        if linea.startswith("{"):
            acceso = json.loads(linea)
            accesos[acceso["id"]] = acceso
        else:
            errores.append(linea)

    zonas = {"peticiones_api": ("requests", "por_ip"),
             "peticiones_salud": ("requests", "salud_ip"),
             "conexiones_api": ("connections", "conex_ip"),
             "conexiones_salud": ("connections", "salud_conex")}
    marcas = set()
    conteo = {}
    ids = set()
    for linea in (evidencia / "http.jsonl").read_text().splitlines():
        dato = json.loads(linea)
        fase, estado = dato["fase"], dato["estado"]
        conteo.setdefault(fase, Counter())[estado] += 1
        if fase == "control_directo":
            continue
        rid, = cabeceras(dato, "X-Request-Id")
        exigir(rid not in ids, f"ID duplicado: {rid}")
        ids.add(rid)
        acceso = accesos[rid]
        exigir(acceso["estado"] == estado and acceso["ruta"] == dato["ruta"].split("?")[0], str(acceso))
        if fase in zonas and estado == 429:
            exigir(acceso["estados_upstream"] in ("", "-") and acceso["upstream"] in ("", "-"), str(acceso))
            marcas.add(fase)
        else:
            exigir(acceso["estados_upstream"] == str(estado) and acceso["upstream"] not in ("", "-"), str(acceso))
    exigir(marcas == set(zonas), f"Faltan rechazos locales: {set(zonas) - marcas}")
    for clase, zona in zonas.values():
        patron = re.compile(rf'limiting {clase}[^\n]*by zone "{zona}"')
        exigir(any(patron.search(linea) for linea in errores), f"Falta el log de {zona}")
    resumen = json.dumps(conteo, indent=2)
    (evidencia / "resumen.json").write_text(resumen + "\n")
    print(resumen)


def ejecutar(contexto, evidencia):
    raiz = Path(__file__).resolve().parents[4]
    evidencia.mkdir(parents=True, exist_ok=False)
    print(f"Evidencias: {evidencia}", flush=True)

    def docker(*argumentos, registro=None, comprobar_codigo=True):
        resultado = subprocess.run(
            ["docker", "--context", contexto, *argumentos], cwd=raiz,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300,
        )
        if registro:
            (evidencia / registro).write_text(resultado.stdout)
        if comprobar_codigo:
            ultimas_lineas = "\n".join(resultado.stdout.splitlines()[-8:])
            exigir(resultado.returncode == 0, f"docker {argumentos[0]}: {ultimas_lineas}")
        return resultado.stdout.strip()

    config = raiz / P08 / "nginx.p08.conf"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=raiz, text=True).strip()
    prefijo = f"p08-429-{uuid4().hex[:10]}"
    red, api, lb, deps = (f"{prefijo}-{sufijo}" for sufijo in ("red", "api", "nginx", "deps"))
    servidor = docker("info", "--format", "{{.ServerVersion}} {{.OSType}}/{{.Architecture}}", registro="docker.log")
    (evidencia / "entorno.json").write_text(json.dumps({
        "utc": datetime.now(timezone.utc).isoformat(), "commit": revision, "contexto": contexto,
        "docker": servidor, "config_sha256": sha256(config.read_bytes()).hexdigest(),
        "proyecto": prefijo,
    }, indent=2) + "\n")
    for imagen in (NGINX, PYTHON):
        if not docker("image", "inspect", imagen, comprobar_codigo=False).startswith("["):
            docker("pull", imagen, registro=f"pull-{imagen.split(':')[0]}.log")
        docker("image", "inspect", "--format", "{{.Id}} {{json .RepoDigests}}", imagen,
               registro=f"imagen-{imagen.split(':')[0]}.log")

    requisitos = f"type=bind,source={raiz / 'requirements.txt'},target=/requirements.txt,readonly"
    codigo = f"type=bind,source={raiz / 'app'},target=/repo/app,readonly"
    volumen = f"{deps}:/venv"
    contenedores = []
    red_creada = False
    volumen_creado = False
    try:
        docker("volume", "create", deps)
        volumen_creado = True
        docker("run", "--rm", "--name", f"{prefijo}-pip", "--mount", requisitos, "-v", volumen, PYTHON, "sh", "-ec",
               "python -m venv /venv; /venv/bin/pip install --disable-pip-version-check --no-cache-dir "
               "-r /requirements.txt; /venv/bin/pip freeze", registro="dependencias-api.log")
        docker("network", "create", "--internal", red)
        red_creada = True
        contenedores.append((api, "api.log"))
        docker("run", "-d", "--name", api, "--network", red, "--network-alias", "api",
               "--mount", codigo, "-v", f"{volumen}:ro", "--tmpfs", "/tmp", "-w", "/repo",
               "-e", "DOMINIO_CARPETA=11-Centro-de-emergencias-112", "-e", "SERVICIO=emergencias",
               "-e", "PAREJA=P08", "-e", "DB_RUTA=/tmp/ensayo.db", "-e", "LIMITE_RPS=1",
               "-e", "CIUDAD_JSON=/tmp/ciudad.json", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONPATH=/repo",
               PYTHON, "sh", "-ec", "printf '%s\\n' '{\"identidad\":\"https://identidad.invalid\"}' > /tmp/ciudad.json; "
               f"exec /venv/bin/python -u {P08}/pruebas/ensayar_429_nginx.py --interno api")
        contenedores.append((lb, "nginx.log"))
        docker("run", "-d", "--name", lb, "--network", red, "--network-alias", "nginx",
               "--mount", f"type=bind,source={config},target=/etc/nginx/nginx.conf,readonly", NGINX)
        docker("exec", lb, "nginx", "-v", registro="nginx-version.log")
        docker("exec", lb, "nginx", "-T", registro="nginx-config.log")
        try:
            docker("exec", api, "python", "-u", f"{P08}/pruebas/ensayar_429_nginx.py", "--interno", "sondas",
                   registro="http.jsonl")
        finally:
            docker("logs", lb, registro="nginx.log", comprobar_codigo=False)
        cruzar(evidencia)
    finally:
        limpieza = []
        for nombre, fichero in reversed(contenedores):
            docker("logs", nombre, registro=fichero, comprobar_codigo=False)
            limpieza.append(docker("rm", "-f", nombre, comprobar_codigo=False))
        if red_creada:
            limpieza.append(docker("network", "rm", red, comprobar_codigo=False))
        if volumen_creado:
            limpieza.append(docker("volume", "rm", deps, comprobar_codigo=False))
        (evidencia / "limpieza.log").write_text("\n".join(limpieza) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contexto", default="desktop-linux")
    parser.add_argument("--evidencia", type=Path)
    parser.add_argument("--interno", choices=("api", "sondas"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.interno == "api":
        servir()
    elif args.interno == "sondas":
        medir()
    elif args.evidencia is not None:
        ejecutar(args.contexto, args.evidencia.resolve())
    else:
        parser.error("indica un directorio nuevo con --evidencia")
