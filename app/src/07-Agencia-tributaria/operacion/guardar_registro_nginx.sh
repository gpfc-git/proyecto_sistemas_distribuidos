#!/bin/sh
# Guarda fuera del volumen lo nuevo del registro de nginx (e07 · Hacienda P05, R4). En la EC2, desde la raíz del repo:
#   sh app/src/07-Agencia-tributaria/operacion/guardar_registro_nginx.sh
# El panel vacía acceso.json al llegar a 50 MB (pasó el 15 de diciembre, a los 4 días): sin esto se pierde el detalle
# petición a petición (IP, ruta, código, User-Agent), que es de donde sale la línea de tiempo de un ataque.
# Deja un .json.gz por día (UTC) en ~/registros_nginx. Recuerda por dónde iba en .pos y solo añade lo nuevo.
set -eu
cd "$(git rev-parse --show-toplevel)"

destino="${REGISTROS_FUERA:-$HOME/registros_nginx}"
fichero=/var/log/nginx/e07/acceso.json

mkdir -p "$destino"
pos=$(cat "$destino/.pos" 2>/dev/null || echo 0)
tam=$(docker compose exec -T lb stat -c %s "$fichero" </dev/null)
[ "$tam" -lt "$pos" ] && pos=0          # el panel lo vació: se empieza otra vez desde el principio
[ "$tam" -eq "$pos" ] && exit 0         # nada nuevo
docker compose exec -T lb tail -c +"$((pos + 1))" "$fichero" </dev/null | head -c "$((tam - pos))" \
  | gzip >> "$destino/acceso-$(date -u +%Y%m%d).json.gz"
echo "$tam" > "$destino/.pos"
