#!/usr/bin/env bash
# Ensayo local sin puertos publicados, con destinos desactivados y volumen propio.
set -euo pipefail
umask 077
if [[ ${1:-} == --validar-ha || ${1:-} == --validar-dns ]]; then
    [[ $# == 1 ]]
    docker --context "${P08_DOCKER_CONTEXT:-default}" info --format '{{.ServerVersion}}'
    control=0
    P08_DNS_CONTROL=anterior bash "$0" || control=$?
    [[ $control == 42 ]] && printf 'Control anterior: fallo reproducido con otra API disponible.\n'
    [[ $control != 0 ]] || printf 'Control anterior: sin fallo observado en esta ejecución.\n'
    dinamico=0
    P08_DNS_CONTROL=dinamico bash "$0" --repeticiones 10 || dinamico=1
    ((dinamico == 0 && (control == 0 || control == 42)))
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
[[ $dns_control == dinamico || $dns_control == estatico || $dns_control == anterior ]]
herramienta="$raiz/app/src/11-Centro-de-emergencias-112/pruebas/sondas_nginx.py"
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
elif [[ $dns_control == anterior ]]; then
    git show f719b4f:app/src/11-Centro-de-emergencias-112/nginx.p08.conf > "$temporal/nginx.anterior.conf"
    # Registra los intentos del control sin cambiar su upstream ni sus timeouts.
    python3 - "$temporal/nginx.anterior.conf" \
        "$raiz/app/src/11-Centro-de-emergencias-112/nginx.p08.conf" <<'PY_LOG'
from pathlib import Path
import sys

control, candidato = map(Path, sys.argv[1:])
nuevo = candidato.read_text()
formato = nuevo.split("  log_format", 1)[1].split(";\n", 1)[0]
anterior = control.read_text().replace("  upstream api {", f"  log_format{formato};\n\n  upstream api {{")
control.write_text(anterior.replace("    listen 80;\n", "    listen 80;\n"
    "    access_log /dev/stdout p08_upstream;\n"
    "    proxy_hide_header X-Request-Id;\n"
    "    add_header X-Request-Id $request_id always;\n"))
PY_LOG
    chmod 644 "$temporal/nginx.anterior.conf"
    cat > "$temporal/control.yaml" <<EOF
services:
  lb:
    volumes:
      - type: bind
        source: $temporal/nginx.anterior.conf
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
archivo = {"estatico": "nginx.conf", "anterior": "nginx.anterior.conf", "dinamico": "nginx.p08.conf"}[sys.argv[2]]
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
nueva_a= nueva_b= lb=
al_salir() {
    local estado=$?
    if [[ -n $lb && -s $temporal/sondas-ha.jsonl ]]; then
        motor logs "$lb" > "$temporal/nginx.log" 2>&1 || true
        if ! python3 "$herramienta" resumen "$temporal/sondas-ha.jsonl" "$temporal/nginx.log" >&2 &&
            ((estado == 0)); then
            estado=1
        fi
        printf 'Detalle por petición: %s/resultado-ha.json\n' "$temporal" >&2
    fi
    if ((estado != 0 && estado != 42)); then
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
motor exec "$lb" nginx -T > "$temporal/nginx-efectivo.conf" 2>&1
printf 'Configuración efectiva de nginx: %s/nginx-efectivo.conf\n' "$temporal"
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

medir_dns() {
    codigo_dns=$(python3 "$herramienta" medir "$temporal/sondas-ha.jsonl" \
        "${P08_DOCKER_CONTEXT:-default}" "$lb" "$1" "${2:-salud/listo}")
}

comprobar_nginx() {
    local fase=$1 ruta fallo=0 replica ip
    printf 'Fase: %s\n' "$fase"
    identificar_replicas
    for ruta in salud/vivo salud/listo info metricas; do
        medir_dns "$fase" "$ruta"
        printf '/%s HTTP %s\n' "$ruta" "$codigo_dns"
        [[ $codigo_dns == 200 ]] || fallo=1
    done
    if ((fallo)); then
        motor exec "$lb" nslookup api >&2 || true
        for replica in "$api_a" "$api_b"; do
            ip=$(ip_del_contenedor "$replica")
            if [[ -n $ip ]]; then
                printf 'Sonda directa desde nginx a %s:8000/salud/listo\n' "$ip" >&2
                motor exec "$lb" wget -T 5 -S -O /dev/null "http://$ip:8000/salud/listo" >&2 || true
            fi
        done
        return 1
    fi
}

confirmar_arranque_replicas "$api_a" "$api_b"
alta_idempotente() {
    motor exec "$1" python -c '
import importlib, json, sqlite3, sys

p08 = importlib.import_module("app.src.11-Centro-de-emergencias-112.dominio")
nuevo = p08.NuevoIncidente(ubicacion="Sector ficticio", gravedad=2, descripcion="Persistencia en ensayo Docker")
respuesta = p08.crear(nuevo, "continuidad-sintetica", {"rol": "ciudadano", "sub": "demo-aislada"})
assert respuesta.status_code == 201
identificador = json.loads(respuesta.body)["id"]
if len(sys.argv) > 1:
    assert respuesta.headers.get("Idempotent-Replayed") == "true"
    assert identificador == sys.argv[1]
    with sqlite3.connect("file:/data/servicio.db?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT id, estado FROM incidentes").fetchall() == [(identificador, "recibido")]
        assert db.execute("SELECT count(*) FROM idempotencia").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM outbox").fetchone() == (0,)
print(identificador)
' "${@:2}"
}
incidente=$(alta_idempotente "$api_a")
leer_incidente() {
    [[ $(alta_idempotente "$1" "$incidente") == "$incidente" ]]
    printf 'Incidente y replay verificados en %s\n' "$1"
}

ip_del_contenedor() {
    motor inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"
}

fallo_continuidad=0
probar_caida() {
    local detenida=$1 superviviente=$2 fase=$3 parada
    comprobar_api_directa "$superviviente"
    motor stop "$detenida" &
    parada=$!
    while kill -0 "$parada" 2>/dev/null; do
        medir_dns "$fase"
        [[ $codigo_dns == 200 ]] || fallo_continuidad=1
        sleep 0.2
    done
    wait "$parada"
    comprobar_api_directa "$superviviente"
    comprobar_nginx "$fase" || fallo_continuidad=1
    leer_incidente "$superviviente"
    motor start "$detenida"
    limite_arranque=$((SECONDS + plazo_arranque_s))
    confirmar_arranque_replicas "$api_a" "$api_b"
    comprobar_nginx "recuperada-$fase" || fallo_continuidad=1
}

probar_reinicio_automatico() {
    local replica=$1 superviviente=$2 fase=$3 antes ahora
    comprobar_api_directa "$superviviente"
    antes=$(motor inspect --format '{{.RestartCount}}' "$replica")
    motor exec "$replica" python -c 'import os, signal; os.kill(1, signal.SIGTERM)'
    limite_arranque=$((SECONDS + plazo_arranque_s))
    while true; do
        medir_dns "$fase"
        [[ $codigo_dns == 200 ]] || fallo_continuidad=1
        ahora=$(motor inspect --format '{{.RestartCount}}' "$replica")
        ((ahora > antes)) && break
        ((SECONDS < limite_arranque)) || return 1
        sleep 0.25
    done
    confirmar_arranque_replicas "$replica"
    comprobar_nginx "recuperada-$fase" || fallo_continuidad=1
    leer_incidente "$replica"
}

comprobar_nginx "inicio"
leer_incidente "$api_b"
if [[ $dns_control != estatico ]]; then
    probar_caida "$api_a" "$api_b" caida-api1
    probar_caida "$api_b" "$api_a" caida-api2
fi
if [[ $dns_control == dinamico ]]; then
    probar_reinicio_automatico "$api_a" "$api_b" reinicio-api1
    probar_reinicio_automatico "$api_b" "$api_a" reinicio-api2
    # Conserva la comprobación de persistencia tras reiniciar todos los procesos P08.
    # Este reinicio deliberado de las dos API no es un ensayo de continuidad.
    ensayo restart api worker-p08 vigilante-p08
    limite_arranque=$((SECONDS + plazo_arranque_s))
    ensayo up -d --no-build --wait --wait-timeout "$plazo_arranque_s"
    confirmar_arranque_replicas "$api_a" "$api_b"
    comprobar_nginx "tras-reinicio-conjunto"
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

python3 "$herramienta" marca "$temporal/sondas-ha.jsonl" inicio_rotacion
motor stop "$api_a" "$api_b" &
parada=$!
while kill -0 "$parada" 2>/dev/null; do
    medir_dns retirada
    [[ $codigo_dns == 200 ]] || fallo_continuidad=1
    sleep 0.25
done
wait "$parada"
[[ $(motor ps -q --filter "label=com.docker.compose.project=$proyecto" | wc -l | tr -d ' ') == 5 ]]
comprobar_api_directa "$nueva_a"
comprobar_api_directa "$nueva_b"
[[ $(motor inspect --format '{{.State.StartedAt}} {{.RestartCount}}' "$lb") == "$arranque_nginx" ]]

limite_dns=$((SECONDS + 15))
aciertos=0
while ((SECONDS < limite_dns && aciertos < 3)); do
    medir_dns recuperacion
    if [[ $codigo_dns == 200 ]]; then
        ((aciertos+=1))
    else
        fallo_continuidad=1
        aciertos=0
    fi
    sleep 0.25
done
if ((aciertos == 3 && SECONDS <= limite_dns)); then
    python3 "$herramienta" marca "$temporal/sondas-ha.jsonl" rotacion_estable
else
    printf 'No se recuperó la sonda tras retirar ambas IP originales.\n' >&2
    fallo_continuidad=1
fi
api_a=$nueva_a
api_b=$nueva_b
comprobar_nginx "tras-rotacion" || fallo_continuidad=1
leer_incidente "$api_a"
leer_incidente "$api_b"
[[ $(motor inspect --format '{{.State.StartedAt}} {{.RestartCount}}' "$lb") == "$arranque_nginx" ]]
printf 'Volumen conservado: %s_datos\n' "$proyecto"
if ((fallo_continuidad)); then
    if [[ $dns_control != dinamico ]] &&
        grep -Eq '"estado": (502|504)[,}]' "$temporal/sondas-ha.jsonl"; then
        exit 42
    fi
    exit 1
fi
