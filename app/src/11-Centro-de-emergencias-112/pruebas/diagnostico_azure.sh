#!/usr/bin/env bash
# Ejecutar en Azure con bash. Solo muestra estados, categorías y recuentos.
set -euo pipefail

cd "$HOME/proyecto_sistemas_distribuidos"
git rev-parse HEAD
git status --short --branch
docker ps -a --filter label=com.docker.compose.project=p08 \
    --format '{{.Names}} {{.Status}}'

printf '\nDisco y memoria\n'
df -hP . "$(docker info --format '{{.DockerRootDir}}')"
free -h

mapfile -t contenedores < <(docker ps -q --filter label=com.docker.compose.project=p08)
for id in "${contenedores[@]}"; do
    servicio=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "$id")
    case "$servicio" in
        api|worker-p08|vigilante-p08) ;;
        *) continue ;;
    esac
    docker inspect --format '{{.Name}} {{.Image}} {{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}} {{.Name}} -> {{.Destination}}{{end}}{{end}}' "$id"
    docker exec -i "$id" python - "$servicio" <<'PY'
import os
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

from app import config


def estado_url(url):
    if not url:
        return "vacía"
    try:
        partes = urlsplit(url)
        if partes.hostname and partes.scheme in {"http", "https"}:
            return partes.scheme
    except ValueError:
        pass
    return "inválida"


version = config.VERSION
print("version_configurada", version if re.fullmatch(r"[a-f0-9]{7,40}|v[0-9.]+", version) else "sin_hash")
print("identidad", estado_url(config.IDENTIDAD_URL),
      "hospital", estado_url(config.url_de("hospital")),
      "notificaciones", estado_url(config.url_de("notificaciones")))
clave = os.environ.get("SERVICIO_CLAVE", "")
print("cuenta_esperada", config.SERVICIO_USUARIO == "servicio-emergencias",
      "credencial", "configurada" if clave and clave != "dev" else "ausente_o_sintética")
if sys.argv[1] == "api":
    try:
        ruta = Path(config.DB_RUTA).absolute().as_uri() + "?mode=ro"
        with sqlite3.connect(ruta, uri=True, timeout=1) as c:
            print("sqlite", c.execute("PRAGMA journal_mode").fetchone()[0])
            print("incidentes_por_estado", c.execute(
                "SELECT estado, count(*) FROM incidentes GROUP BY estado"
            ).fetchall())
            print("outbox_total_pendientes_reintentados", c.execute(
                """SELECT count(*), coalesce(sum(enviado=0), 0),
                          coalesce(sum(enviado=0 AND intentos>0), 0) FROM outbox"""
            ).fetchone())
    except sqlite3.Error as error:
        print("lectura_sqlite", type(error).__name__)
PY
    case "$servicio" in
        worker-p08|vigilante-p08)
            docker logs --since 15m --tail 200 "$id" 2>&1 | python3 -c '
import collections
import json
import sys

mensajes = {
    "intento_asignacion", "intento_fallido", "worker_sqlite_ocupado", "worker_fallo",
    "critico_escalado", "vigilante_sqlite_ocupado", "vigilante_fallo",
}
resultados = {
    "asignado", "sin_camas", "asignacion_sin_acuerdo", "hospital_sin_configurar",
    "circuito_abierto", "timeout", "error_http", "dependencia_no_disponible",
    "hospital_transporte_inseguro", "identidad_transporte_inseguro", "reserva_obsoleta",
}
conteos = collections.Counter()
omitidos = 0
for linea in sys.stdin:
    try:
        dato = json.loads(linea)
    except ValueError:
        dato = {}
    if not isinstance(dato, dict) or not isinstance(dato.get("msg"), str) or dato["msg"] not in mensajes:
        omitidos += 1
        continue
    detalle = dato.get("resultado")
    etiqueta = dato["msg"]
    if isinstance(detalle, str) and detalle in resultados:
        etiqueta += "/" + detalle
    conteos[etiqueta] += 1
print("logs_recientes", dict(conteos), "otras_lineas", omitidos)
'
            ;;
    esac
done

printf '\nHTTP en localhost\n'
for ruta in salud/vivo salud/listo info metricas v1/panel; do
    printf '%s ' "$ruta"
    curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' "http://127.0.0.1/$ruta"
done
curl -fsS --max-time 5 http://127.0.0.1/info | python3 -c '
import json
import re
import sys

version = json.load(sys.stdin).get("version")
if isinstance(version, str) and re.fullmatch(r"[a-f0-9]{7,40}|v[0-9.]+", version):
    print("version_http", version)
'
curl -fsS --max-time 5 http://127.0.0.1/metricas | python3 -c '
import json
import sys

dato = json.load(sys.stdin)
campos = ("peticiones", "errores_5xx", "p50_ms", "p99_ms", "en_curso", "eventos_pendientes")
print({k: dato[k] for k in campos if type(dato.get(k)) in (int, float)})
'
