#!/usr/bin/env bash
# Ensayo local sin puertos publicados, con destinos desactivados y volumen propio.
set -euo pipefail
umask 077
if [[ ${1:-} == --repeticiones ]]; then
    [[ $# == 2 && $2 =~ ^[1-9][0-9]*$ ]]
    for ((i = 1; i <= $2; i++)); do
        printf 'Ensayo %s/%s con SQLite nueva\n' "$i" "$2"
        bash "$0"
    done
    exit 0
fi
cd "${P08_RAIZ_ENSAYO:-$(dirname "$0")/../../../..}"
raiz=$PWD
temporal=$(mktemp -d "${TMPDIR:-/tmp}/p08-replicas.XXXXXXXX")
proyecto="p08-replicas-$(basename "$temporal" | cut -d. -f2 | tr '[:upper:]' '[:lower:]')"
revision=$(git rev-parse --short HEAD)
export COMPOSE_PROFILES= SERVICIO=emergencias VERSION="$revision" SERVICIO_CLAVE=sintetica-local
export P08_ENV_FILE="$temporal/ensayo.env"
export P08_CIUDAD_FILE="$temporal/ciudad.json"
cat > "$P08_ENV_FILE" <<EOF
SERVICIO=emergencias
PAREJA=P08
DOMINIO_CARPETA=11-Centro-de-emergencias-112
VERSION=$revision
SERVICIO_USUARIO=servicio-emergencias-sintetico
SERVICIO_CLAVE=sintetica-local
URL_HOSPITAL=
URL_NOTIFICACIONES=
EOF
printf '%s\n' '{"identidad":"https://identidad.invalid"}' > "$P08_CIUDAD_FILE"
chmod 644 "$P08_CIUDAD_FILE"
cat > "$temporal/aislado.yaml" <<'EOF'
services:
  lb:
    ports: !reset []
networks:
  default:
    internal: true
EOF
ensayo() {
    docker --context "${P08_DOCKER_CONTEXT:-default}" compose -p "$proyecto" --env-file "$P08_ENV_FILE" \
      -f "$raiz/compose.yaml" -f "$raiz/app/src/11-Centro-de-emergencias-112/compose.p08.yaml" \
      -f "$temporal/aislado.yaml" "$@"
}
motor() { docker --context "${P08_DOCKER_CONTEXT:-default}" "$@"; }

ensayo config --format json | python3 -c '
import json, sys
p = json.load(sys.stdin)
assert p["networks"]["default"]["internal"] is True
assert set(p["services"]) == {"api", "lb", "worker-p08", "vigilante-p08"}
assert all(not servicio.get("ports") for servicio in p["services"].values())
assert p["volumes"]["datos"]["name"] == sys.argv[1] + "_datos"
assert p["services"]["api"]["deploy"]["replicas"] == 2
for name in ("api", "worker-p08", "vigilante-p08"):
    env = p["services"][name]["environment"]
    assert env["URL_HOSPITAL"] == env["URL_NOTIFICACIONES"] == ""
    assert env["SERVICIO_CLAVE"] == "sintetica-local"
print("Compose de ensayo validado")
' "$proyecto"
if [[ ${1:-} == --solo-config ]]; then
    exit 0
fi
[[ $# == 0 ]]
case $(motor context inspect "${P08_DOCKER_CONTEXT:-default}" --format '{{.Endpoints.docker.Host}}') in
    unix://*) ;;
    *) printf 'Seleccionad un contexto Docker local con socket Unix.\n' >&2; exit 1 ;;
esac
printf 'Proyecto aislado %s. Archivos temporales en %s.\n' "$proyecto" "$temporal"
ensayo build api
al_salir() {
    local estado=$?
    if ((estado != 0)); then
        ensayo logs --no-color --timestamps --tail 60 lb api >&2 || true
    fi
    if ! ensayo stop >&2 && ((estado == 0)); then
        estado=1
    fi
    exit "$estado"
}
trap al_salir EXIT
plazo_arranque_s=90
limite_arranque=$((SECONDS + plazo_arranque_s))
ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
printf '%s\n' 'Cinco contenedores del ensayo'
ensayo ps
[[ $(ensayo ps -q | wc -l | tr -d ' ') == 5 ]]
lb=$(ensayo ps -q lb)
read -r api_a api_b < <(ensayo ps -q api | paste -sd ' ' -)
[[ -n $api_a && -n $api_b && $api_a != "$api_b" ]]

identificar_replicas() {
    motor inspect --format '{{.Name}} estado={{.State.Status}} salud={{.State.Health.Status}} ip={{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' \
        "$api_a" "$api_b"
}

comprobar_api_directa() {
    motor exec "$1" python -c '
from urllib.request import ProxyHandler, build_opener

cliente = build_opener(ProxyHandler({}))
for ruta in ("salud/vivo", "salud/listo"):
    with cliente.open(f"http://127.0.0.1:8000/{ruta}", timeout=2) as respuesta:
        assert respuesta.status == 200
        print(f"/{ruta} HTTP {respuesta.status}")
'
}

confirmar_arranque_replicas() {
    local replica iniciado logs listos
    for replica in "$api_a" "$api_b"; do
        iniciado=$(motor inspect --format '{{.State.StartedAt}}' "$replica")
        while true; do
            logs=$(motor logs --since "$iniciado" "$replica" 2>&1)
            if grep -Eq 'Application startup failed|Child process .* died|Finished server process' <<<"$logs"; then
                printf 'Un worker salió o falló durante el arranque en %s\n' "$replica" >&2
                return 1
            fi
            listos=$(awk '/Application startup complete[.]/ { ++n } END { print n+0 }' <<<"$logs")
            [[ $listos == 2 ]] && break
            if ((listos > 2 || SECONDS >= limite_arranque)); then
                printf 'La API %s registró %s arranques de worker; se esperaban dos.\n' "$replica" "$listos" >&2
                return 1
            fi
            sleep 0.25
        done
        printf 'API %s: dos workers completaron el arranque; sondas directas\n' "$replica"
        comprobar_api_directa "$replica"
    done
}

comprobar_nginx() {
    local fase=$1 ruta salida codigo fallo=0 replica ip
    printf 'Fase: %s\n' "$fase"
    identificar_replicas
    for ruta in salud/vivo salud/listo info metricas; do
        printf 'Nginx GET /%s\n' "$ruta"
        if salida=$(motor exec "$lb" wget -T 5 -S -O /dev/null "http://127.0.0.1/$ruta" 2>&1); then
            codigo=$(awk '$1 ~ /^HTTP\// {print $2}' <<<"$salida")
            if [[ $codigo == 200 ]]; then
                printf '/%s HTTP 200\n' "$ruta"
                continue
            fi
        fi
        printf 'Fallo en %s, GET /%s\n%s\n' "$fase" "$ruta" "$salida" >&2
        fallo=1
    done
    if ((fallo)); then
        motor exec "$lb" nslookup api >&2 || true
        for replica in "$api_a" "$api_b"; do
            ip=$(motor inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$replica")
            if [[ -n $ip ]]; then
                printf 'Sonda directa desde nginx a %s:8000/salud/listo\n' "$ip" >&2
                motor exec "$lb" wget -T 5 -S -O /dev/null "http://$ip:8000/salud/listo" >&2 || true
            fi
        done
        return 1
    fi
}

confirmar_arranque_replicas
incidente=$(motor exec "$api_a" python -c '
from importlib import import_module
from app.comun import db
repo = import_module("app.src.11-Centro-de-emergencias-112.repositorio")
with db.transaccion() as c:
    incidente = repo.crear_incidente(c, "demo-aislada", repo.NuevoIncidente(
        ubicacion="Sector ficticio", gravedad=2, descripcion="Persistencia en ensayo Docker"))
print(incidente.id)
')
leer_incidente() {
    motor exec "$1" python -c '
import sqlite3, sys
with sqlite3.connect("file:/data/servicio.db?mode=ro", uri=True) as db:
    assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert db.execute("SELECT id, estado FROM incidentes").fetchall() == [(sys.argv[1], "recibido")]
print("Incidente sintético conservado")
' "$incidente"
}

comprobar_nginx "inicio con dos réplicas"
confirmar_arranque_replicas
motor stop "$api_a"
comprobar_nginx "con una réplica detenida"
comprobar_api_directa "$api_b"
leer_incidente "$api_b"
motor start "$api_a"
ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
ensayo restart api worker-p08 vigilante-p08
limite_arranque=$((SECONDS + plazo_arranque_s))
ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
confirmar_arranque_replicas
comprobar_nginx "tras reiniciar y recuperar las dos réplicas"
for replica in $(ensayo ps -q api); do
    leer_incidente "$replica"
done
printf 'Ensayo finalizado. Volumen conservado: %s_datos\n' "$proyecto"
