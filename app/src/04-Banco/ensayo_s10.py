"""Reproduce S10 en un equipo de pruebas con Docker local y Compose v2.

Desde la raíz, ejecuta `python app/src/04-Banco/ensayo_s10.py` con Python 3.11+
y las imágenes locales ciudad-banco:v1 y nginx:1.27-alpine ya disponibles.
Usa una red interna sin puertos publicados, un volumen nuevo y la identidad
ficticia. No lee el .env del Banco. Retira su proyecto al terminar.

Los tres lotes pasan por nginx. La parada y las recargas se hacen entre lotes.
Una respuesta 5xx invalida el ensayo aunque el reintento llegue a funcionar.
"""

import inspect
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

BANCO = Path(__file__).resolve().parent
RAIZ = BANCO.parents[2]
BASE = """services:
  identidad:
    image: ciudad-banco:v1
    command: ["python", "dev/identidad_falsa.py"]
    environment:
      NO_PROXY: "*"
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9000/salud/listo')"]
      interval: 3s
      timeout: 2s
      retries: 10
  api:
    image: ciudad-banco:v1
    depends_on:
      identidad: {condition: service_healthy}
    deploy:
      replicas: 2
    environment:
      SERVICIO: banco
      PAREJA: P04
      DB_RUTA: /data/servicio.db
      IDENTIDAD_URL: http://identidad:9000
      URL_HACIENDA: http://127.0.0.1:1
      URL_NOTIFICACIONES: http://127.0.0.1:1
      LIMITE_RPS: "1000"
      CIUDAD_JSON: ""
      NO_PROXY: "*"
      no_proxy: "*"
    volumes: ["datos:/data"]
  lb:
    image: nginx:1.27-alpine
    depends_on:
      api: {condition: service_healthy}
    volumes: ["./nginx.conf:/etc/nginx/nginx.conf:ro"]
networks:
  default:
    internal: true
volumes:
  datos: {}
"""


def lote(fase):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from http.client import HTTPConnection, HTTPException
    from pathlib import Path
    from time import monotonic
    from uuid import uuid4

    errores = []

    def pedir(ruta, cuerpo=None, cabeceras=None, servidor="lb"):
        conexion = HTTPConnection(servidor, timeout=6)
        try:
            metodo = "GET" if cuerpo is None else "POST"
            datos = None if cuerpo is None else json.dumps(cuerpo).encode()
            conexion.request(
                metodo,
                ruta,
                datos,
                {"Content-Type": "application/json", **(cabeceras or {})},
            )
            r = conexion.getresponse()
            return r.status, r.read()
        finally:
            conexion.close()

    def autenticar(nombre):
        codigo, datos = pedir(
            "/v1/tokens", {"usuario": nombre, "clave": "dev"}, servidor="identidad:9000"
        )
        if codigo != 200:
            raise RuntimeError(f"Identidad ficticia devolvió {codigo}")
        return {"Authorization": "Bearer " + json.loads(datos)["token"]}

    def enviar(ruta, cuerpo, usuario, clave=None):
        cabeceras = {**usuario, "Idempotency-Key": clave or str(uuid4())}
        for _ in range(5):
            try:
                codigo, datos = pedir("/v1/" + ruta, cuerpo, cabeceras)
            except (OSError, HTTPException):
                errores.append("transporte")
                continue
            if codigo == 201:
                return json.loads(datos)
            errores.append(codigo)
            if codigo not in (502, 503, 504):
                break
        raise RuntimeError(f"{ruta}: {errores}")

    def leer(ruta, usuario=None):
        codigo, datos = pedir(ruta, cabeceras=usuario)
        if codigo != 200:
            raise RuntimeError(f"{ruta}: HTTP {codigo}")
        return json.loads(datos)

    servicio = autenticar("servicio-registro")
    titular = autenticar("ana")
    inspector = autenticar("inspector")
    archivo = Path("/tmp/ensayo_s10.json")
    if fase == 0:
        cuentas = [
            enviar("cuentas", {"titular": n}, servicio)["iban"] for n in ("ana", "luis")
        ]
        enviar("depositos", {"iban": cuentas[0], "importe_cent": 2400}, servicio)
        archivo.write_text(json.dumps(cuentas))
    origen, destino = json.loads(archivo.read_text())

    def transferir(i):
        cuerpo = {"origen": origen, "destino": destino, "importe_cent": 100}
        return enviar("transferencias", cuerpo, titular, f"p04-prueba-{i}")

    inicio = monotonic()
    primero = fase * 8
    with ThreadPoolExecutor(max_workers=4) as grupo:
        respuestas = list(grupo.map(transferir, range(primero, primero + 8)))
    if transferir(primero) != respuestas[0]:
        raise RuntimeError("La misma clave no devolvió la respuesta original")
    auditoria = leer("/v1/auditoria", inspector)
    cuadra = leer("/v1/analitica", inspector)["cuadra"]
    pendientes = leer("/metricas")["eventos_pendientes"]
    print(
        json.dumps(
            dict(
                lote=fase + 1,
                segundos=round(monotonic() - inicio, 3),
                repetidas=1,
                pendientes=pendientes,
                cuadra=cuadra,
                errores=errores,
                **auditoria,
            )
        ),
        flush=True,
    )
    if (
        errores
        or not cuadra
        or auditoria["transferencias"] != primero + 8
        or auditoria["suma_saldos_cent"] != 2400
        or auditoria["total_depositado_cent"] != 2400
        or auditoria["saldos_negativos"] != 0
        or pendientes != 1 + 2 * (primero + 8)
    ):
        raise RuntimeError("El lote no superó las comprobaciones")


def preparar(carpeta):
    destino = carpeta / BANCO.relative_to(RAIZ)
    destino.mkdir(parents=True)
    for fichero in ("dominio.py", "s10.py", "compose.banco.yaml"):
        shutil.copyfile(BANCO / fichero, destino / fichero)
    nginx = (RAIZ / "nginx.conf").read_text(encoding="utf-8")
    registro = """http {
  log_format ensayo 'S10 $status $upstream_status';
  access_log /var/log/nginx/access.log ensayo;
"""
    (carpeta / "nginx.conf").write_text(
        nginx.replace("http {", registro, 1), encoding="utf-8"
    )
    (carpeta / "compose.yaml").write_text(BASE, encoding="utf-8")
    (carpeta / "vacio.env").touch()
    return destino / "compose.banco.yaml"


def ensayo(carpeta):
    proyecto = "p04s10" + secrets.token_hex(10)
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}

    def ejecutar(*args, entrada=None):
        return subprocess.check_output(
            args, cwd=carpeta, env=entorno, timeout=110, input=entrada, encoding="utf-8"
        ).strip()

    host = entorno.get("DOCKER_HOST") or ejecutar(
        "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    )
    if not host.startswith(("unix:///", "npipe:////./pipe/")):
        raise RuntimeError("Se necesita un motor Docker local")
    entorno.pop("DOCKER_CONTEXT", None)
    entorno["DOCKER_HOST"] = host
    entorno["COMPOSE_DISABLE_ENV_FILE"] = "1"
    overlay = preparar(carpeta)

    def compose(*args, entrada=None):
        return ejecutar(
            "docker",
            "compose",
            "-p",
            proyecto,
            "--env-file",
            "vacio.env",
            "-f",
            "compose.yaml",
            "-f",
            str(overlay),
            *args,
            entrada=entrada,
        )

    def recursos():
        return any(
            ejecutar(
                "docker",
                tipo,
                "ls",
                "-q",
                *extra,
                "--filter",
                "label=com.docker.compose.project=" + proyecto,
            )
            for tipo, extra in (("container", ["-a"]), ("network", []), ("volume", []))
        )

    def fase(numero, replicas):
        ids = compose("ps", "--status", "running", "-q", "api").split()
        if len(ids) != replicas:
            raise RuntimeError(f"Se esperaban {replicas} réplicas")
        por_numero = {}
        for api in json.loads(ejecutar("docker", "inspect", *ids)):
            marcas = api["Config"]["Labels"]
            if (
                marcas["com.docker.compose.project"] != proyecto
                or api["State"]["Health"]["Status"] != "healthy"
                or marcas["com.docker.compose.service"] != "api"
                or api["Config"]["Cmd"][-2:] != ["--workers", "2"]
            ):
                raise RuntimeError("Réplica inesperada o sin salud")
            por_numero[marcas["com.docker.compose.container-number"]] = api["Id"]
        if set(por_numero) != ({"2"} if replicas == 1 else {"1", "2"}):
            raise RuntimeError("No están en marcha las réplicas previstas")
        print(f"Réplicas sanas: {replicas}", flush=True)
        programa = inspect.getsource(lote) + f"\nlote({numero})\n"
        print(
            compose("exec", "-T", "identidad", "python", "-IB", "-", entrada=programa),
            flush=True,
        )
        return por_numero.get("1")

    config = json.loads(compose("config", "--format", "json"))
    if (
        set(config["networks"]) != {"default"}
        or not config["networks"]["default"]["internal"]
        or config["networks"]["default"]["name"] != proyecto + "_default"
        or set(config["volumes"]) != {"datos"}
        or config["volumes"]["datos"]["name"] != proyecto + "_datos"
        or set(config["services"]) != {"api", "lb", "identidad"}
        or any(
            s.get("ports") or s.get("network_mode") for s in config["services"].values()
        )
        or ejecutar(
            "docker", "network", "ls", "-q", "--filter", f"name=^{proyecto}_default$"
        )
        or recursos()
        or ejecutar(
            "docker", "volume", "ls", "-q", "--filter", f"name=^{proyecto}_datos$"
        )
    ):
        raise RuntimeError("No se pudo garantizar el aislamiento del ensayo")
    print(f"Proyecto temporal {proyecto}", flush=True)
    inicio = (
        "up",
        "-d",
        "--wait",
        "--wait-timeout",
        "60",
        "--no-build",
        "--pull",
        "never",
    )
    try:
        compose(*inicio)
        if (
            ejecutar(
                "docker",
                "network",
                "inspect",
                proyecto + "_default",
                "--format",
                "{{.Internal}}",
            )
            != "true"
        ):
            raise RuntimeError("La red del ensayo no es interna")
        primera = fase(0, 2)
        ejecutar("docker", "stop", "-t", "10", primera)
        compose("exec", "-T", "lb", "nginx", "-s", "reload")
        fase(1, 1)
        compose(*inicio)
        compose("exec", "-T", "lb", "nginx", "-s", "reload")
        fase(2, 2)
        log = compose("logs", "--no-color", "--no-log-prefix", "lb")
        estados = re.findall(r"^S10 (.+)$", log, re.MULTILINE)
        if len(estados) != 39 or any(re.search(r"\b5\d\d\b", s) for s in estados):
            raise RuntimeError(
                "Registro incompleto o error 5xx en nginx o sus réplicas"
            )
    finally:
        compose("down", "--volumes", "--timeout", "8")
        if recursos():
            raise RuntimeError(f"Quedan recursos del ensayo {proyecto}")
    print("S10_OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="p04s10-") as temporal:
        ensayo(Path(temporal))
