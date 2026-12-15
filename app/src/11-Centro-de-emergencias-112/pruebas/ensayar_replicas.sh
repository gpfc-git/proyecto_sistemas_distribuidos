#!/usr/bin/env bash
# Ensayo local sin puertos publicados, con destinos desactivados y volumen propio.
set -euo pipefail
umask 077
if [[ ${1:-} == --validar-dns ]]; then
    [[ $# == 1 ]]
    docker --context "${P08_DOCKER_CONTEXT:-default}" info --format '{{.ServerVersion}}'
    control=0
    P08_DNS_CONTROL=estatico bash "$0" || control=1
    dinamico=0
    P08_DNS_CONTROL=dinamico bash "$0" --repeticiones 10 || dinamico=1
    ((control + dinamico == 0))
    exit
fi
if [[ ${1:-} == --repeticiones ]]; then
    [[ $# == 2 && $2 =~ ^[1-9][0-9]*$ ]]
    fallos=0
    for ((i = 1; i <= $2; i++)); do
        printf 'Ensayo %s/%s con SQLite nueva\n' "$i" "$2"
        if ! bash "$0"; then
            ((fallos+=1))
        fi
    done
    printf 'Ensayos completados: %s/%s correctos.\n' "$(($2 - fallos))" "$2"
    ((fallos == 0))
    exit
fi
cd "${P08_RAIZ_ENSAYO:-$(dirname "$0")/../../../..}"
raiz=$PWD
dns_control=${P08_DNS_CONTROL:-dinamico}
[[ $dns_control == dinamico || $dns_control == estatico ]]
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
if [[ $dns_control == estatico ]]; then
    cat > "$temporal/control.yaml" <<'EOF'
services:
  lb:
    image: nginx:1.27.5-alpine
    volumes:
      - type: bind
        source: ./nginx.conf
        target: /etc/nginx/nginx.conf
        read_only: true
        bind:
          create_host_path: false
EOF
else
    printf '{}\n' > "$temporal/control.yaml"
fi
ensayo() {
    docker --context "${P08_DOCKER_CONTEXT:-default}" compose -p "$proyecto" --env-file "$P08_ENV_FILE" \
      -f "$raiz/compose.yaml" -f "$raiz/app/src/11-Centro-de-emergencias-112/compose.p08.yaml" \
      -f "$temporal/aislado.yaml" -f "$temporal/control.yaml" "$@"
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
assert p["services"]["lb"]["image"] == "nginx:1.27.5-alpine"
montajes = [v for v in p["services"]["lb"]["volumes"] if v["target"] == "/etc/nginx/nginx.conf"]
archivo = "nginx.conf" if sys.argv[2] == "estatico" else "nginx.p08.conf"
assert len(montajes) == 1 and montajes[0]["read_only"]
assert montajes[0]["source"].rsplit("/", 1)[-1] == archivo
for name in ("api", "worker-p08", "vigilante-p08"):
    env = p["services"][name]["environment"]
    assert env["URL_HOSPITAL"] == env["URL_NOTIFICACIONES"] == ""
    assert env["SERVICIO_CLAVE"] == "sintetica-local"
print("Compose de ensayo validado")
' "$proyecto" "$dns_control"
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
nueva_a= nueva_b=
al_salir() {
    local estado=$?
    if ((estado != 0)); then
        ensayo logs --no-color --timestamps --tail 60 lb api >&2 || true
    fi
    for replica in "$nueva_a" "$nueva_b"; do
        if [[ -n $replica ]] && ! motor stop "$replica" >&2 && ((estado == 0)); then
            estado=1
        fi
    done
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
[[ -n $lb ]]
version_nginx=$(motor exec "$lb" nginx -v 2>&1)
printf 'Modo %s. %s\n' "$dns_control" "$version_nginx"
[[ $version_nginx == 'nginx version: nginx/1.27.5' ]]
arranque_nginx=$(motor inspect --format '{{.State.StartedAt}} {{.RestartCount}}' "$lb")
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
    for replica in "$@"; do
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

confirmar_arranque_replicas "$api_a" "$api_b"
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

ip_del_contenedor() {
    motor inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"
}

# Sondas durante la sustitución. Un error de transporte queda registrado como 000.
medir_dns() {
    local fase=$1 respuesta
    respuesta=$(motor exec "$lb" wget -T 5 -S -O /dev/null http://127.0.0.1/salud/listo 2>&1) || true
    codigo_dns=$(awk '{
        for (i=1; i<NF; i++)
            if ($i ~ /^HTTP\/[0-9.]+$/ && $(i+1) ~ /^[1-5][0-9][0-9]$/) codigo=$(i+1)
    } END {print codigo}' <<<"$respuesta")
    codigo_dns=${codigo_dns:-000}
    printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$fase" "$codigo_dns" >> "$temporal/sondas-dns.tsv"
}

comprobar_nginx "inicio con dos réplicas"
if [[ $dns_control == dinamico ]]; then
    confirmar_arranque_replicas "$api_a" "$api_b"
    motor stop "$api_a"
    comprobar_nginx "con una réplica detenida"
    comprobar_api_directa "$api_b"
    leer_incidente "$api_b"
    motor start "$api_a"
    ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
    ensayo restart api worker-p08 vigilante-p08
    limite_arranque=$((SECONDS + plazo_arranque_s))
    ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
    confirmar_arranque_replicas "$api_a" "$api_b"
    comprobar_nginx "tras reiniciar y recuperar las dos réplicas"
    leer_incidente "$api_a"
    leer_incidente "$api_b"
fi

# Arrancan con las IP anteriores todavía ocupadas. Docker asigna las nuevas IP.
# Ambos reemplazos heredan el volumen y anuncian el mismo alias de servicio.
anterior_a=$(ip_del_contenedor "$api_a")
anterior_b=$(ip_del_contenedor "$api_b")
nueva_a=$(ensayo run -d -T --no-deps --use-aliases api)
nueva_b=$(ensayo run -d -T --no-deps --use-aliases api)
limite_arranque=$((SECONDS + plazo_arranque_s))
confirmar_arranque_replicas "$nueva_a" "$nueva_b"
actual_a=$(ip_del_contenedor "$nueva_a")
actual_b=$(ip_del_contenedor "$nueva_b")
printf 'IP anteriores %s %s. IP nuevas %s %s.\n' "$anterior_a" "$anterior_b" "$actual_a" "$actual_b"
[[ -n $anterior_a && -n $anterior_b && -n $actual_a && -n $actual_b ]]
[[ $actual_a != "$actual_b" && $actual_a != "$anterior_a" && $actual_a != "$anterior_b" ]]
[[ $actual_b != "$anterior_a" && $actual_b != "$anterior_b" ]]
leer_incidente "$nueva_a"
leer_incidente "$nueva_b"
medir_dns antes
[[ $codigo_dns == 200 ]]

motor stop "$api_a" "$api_b" &
parada=$!
while kill -0 "$parada" 2>/dev/null; do
    medir_dns retirada
    sleep 0.25
done
wait "$parada"
[[ $(motor ps -q --filter "label=com.docker.compose.project=$proyecto" | wc -l | tr -d ' ') == 5 ]]
comprobar_api_directa "$nueva_a"
comprobar_api_directa "$nueva_b"
[[ $(motor inspect --format '{{.State.StartedAt}} {{.RestartCount}}' "$lb") == "$arranque_nginx" ]]

if [[ $dns_control == estatico ]]; then
    # El control falla por una respuesta de nginx, nunca por falta de una API nueva.
    medir_dns retiradas
    cat "$temporal/sondas-dns.tsv"
    [[ $codigo_dns == 502 || $codigo_dns == 504 ]]
    printf 'Control estático reproducido: nginx devolvió %s con ambas API nuevas disponibles.\n' "$codigo_dns"
    exit 0
fi

limite_dns=$((SECONDS + 15))
aciertos=0
while ((SECONDS < limite_dns && aciertos < 3)); do
    medir_dns recuperacion
    if [[ $codigo_dns == 200 ]]; then
        ((aciertos+=1))
    else
        aciertos=0
    fi
    sleep 0.25
done
cat "$temporal/sondas-dns.tsv"
awk '{n[$3]++} END {printf "Sondas durante el cambio: 200=%d 502=%d 504=%d otros=%d\n",
    n["200"], n["502"], n["504"], NR-n["200"]-n["502"]-n["504"]}' "$temporal/sondas-dns.tsv"
[[ $aciertos == 3 ]]
api_a=$nueva_a
api_b=$nueva_b
comprobar_nginx "tras retirar las dos IP anteriores sin reiniciar nginx"
leer_incidente "$api_a"
leer_incidente "$api_b"
[[ $(motor inspect --format '{{.State.StartedAt}} {{.RestartCount}}' "$lb") == "$arranque_nginx" ]]
printf 'Ensayo finalizado. Volumen conservado: %s_datos\n' "$proyecto"
