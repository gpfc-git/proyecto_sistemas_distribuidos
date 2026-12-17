#!/usr/bin/env bash
# Ejecutar en Azure con bash. Solo muestra estados, categorías y recuentos.
set -euo pipefail

proyecto=${P08_DIAGNOSTICO_PROYECTO:-p08}
puerto=${P08_DIAGNOSTICO_PUERTO:-80}
[[ "$puerto" =~ ^[0-9]+$ ]]
base="http://127.0.0.1:$puerto"
cd "${P08_DIAGNOSTICO_CHECKOUT:-$HOME/proyecto_sistemas_distribuidos}"
git rev-parse HEAD
git --no-optional-locks status --short --branch
docker ps -a --filter "label=com.docker.compose.project=$proyecto" \
    --format '{{.Names}} {{.Status}}'

printf '\nDisco y memoria\n'
df -hP . "$(docker info --format '{{.DockerRootDir}}')"
free -h

mapfile -t contenedores < <(docker ps -q --filter "label=com.docker.compose.project=$proyecto")
for id in "${contenedores[@]}"; do
    servicio=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "$id")
    case "$servicio" in
        api|worker-p08|vigilante-p08) ;;
        *) continue ;;
    esac
    docker inspect --format '{{.Name}} {{.Image}} {{.State.Status}} reinicios={{.RestartCount}} salud={{if .State.Health}}{{.State.Health.Status}}{{else}}sin_healthcheck{{end}} {{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}} {{.Name}} -> {{.Destination}}{{end}}{{end}}' "$id"
    imagen=$(docker inspect --format '{{.Image}}' "$id")
    revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$imagen")
    if [[ "$revision" =~ ^[a-f0-9]{40}$ ]]; then
        printf 'revision_oci %s\n' "$revision"
    else
        printf 'revision_oci sin_sha\n'
    fi
    docker exec -i "$id" python - "$servicio" <<'PY'
import os
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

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
    cliente = build_opener(ProxyHandler({}))
    for endpoint in ("salud/vivo", "salud/listo"):
        try:
            with cliente.open(f"http://127.0.0.1:8000/{endpoint}", timeout=3) as respuesta:
                print("replica", endpoint, respuesta.status)
        except (URLError, TimeoutError) as error:
            print("replica", endpoint, getattr(error, "code", type(error).__name__))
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
    docker logs --since 15m --tail 200 "$id" 2>&1 | python3 -c '
import collections
import json
import sys

mensajes = {
    "intento_asignacion", "intento_fallido", "worker_sqlite_ocupado", "worker_fallo",
    "critico_escalado", "vigilante_sqlite_ocupado", "vigilante_fallo",
}
resultados = {
    "asignado", "sin_camas", "asignacion_sin_acuerdo", "pendiente_confirmacion_hospital",
    "hospital_sin_configurar",
    "circuito_abierto", "timeout", "error_http", "dependencia_no_disponible",
    "hospital_transporte_inseguro", "identidad_transporte_inseguro", "reserva_obsoleta",
    "confirmacion_sqlite_ocupado", "reintento_sqlite_ocupado",
}
conteos = collections.Counter()
omitidos = 0
for linea in sys.stdin:
    try:
        dato = json.loads(linea)
    except ValueError:
        dato = {}
    mensaje = dato.get("msg") if isinstance(dato, dict) else None
    if not isinstance(mensaje, str):
        omitidos += 1
    elif mensaje in mensajes:
        detalle = dato.get("resultado")
        etiqueta = mensaje + "/" + detalle if isinstance(detalle, str) and detalle in resultados else mensaje
        conteos[etiqueta] += 1
    elif mensaje == "peticion":
        codigo = dato.get("codigo")
        if type(codigo) is int and 100 <= codigo <= 599:
            conteos[f"http_{codigo // 100}xx"] += 1
        else:
            omitidos += 1
    elif mensaje.startswith("outbox P08:"):
        conteos["outbox_fallo"] += 1
    else:
        omitidos += 1
print("logs_recientes", dict(conteos), "otras_lineas", omitidos)
'
done

printf '\nHTTP en localhost\n'
for ruta in salud/vivo salud/listo info metricas v1/panel v1/auditoria; do
    printf '%s ' "$ruta"
    curl --noproxy '*' -sS --max-time 5 -o /dev/null -w '%{http_code}\n' "$base/$ruta"
done
curl --noproxy '*' -fsS --max-time 5 "$base/info" | python3 -c '
import json
import re
import sys

version = json.load(sys.stdin).get("version")
if isinstance(version, str) and re.fullmatch(r"[a-f0-9]{7,40}|v[0-9.]+", version):
    print("version_http", version)
'
curl --noproxy '*' -fsS --max-time 5 "$base/metricas" | python3 -c '
import json
import sys

dato = json.load(sys.stdin)
campos = ("peticiones", "errores_5xx", "p50_ms", "p99_ms", "en_curso", "eventos_pendientes")
print({k: dato[k] for k in campos if type(dato.get(k)) in (int, float)})
'
