#!/bin/sh
# Saca del volumen de Docker la última copia de seguridad (e07 · Hacienda P05, S9). En la EC2, desde la raíz del repo:
#   sh app/src/07-Agencia-tributaria/operacion/sacar_copias.sh
# copia_seguridad.py deja las copias en /data/copias, dentro del mismo volumen que la base de datos: un
# docker compose down -v o un volumen dañado se llevaría las dos cosas. Esto deja la última en ~/copias,
# comprobada (integrity_check) antes de darle su nombre: un .db en ~/copias siempre está comprobado.
# Sigue en el mismo disco: para aguantar la pérdida de la máquina hay que traerlas con scp (DATOS_CAP.md).
set -eu
cd "$(git rev-parse --show-toplevel)"

destino="${COPIAS_FUERA:-$HOME/copias}"
guardar="${COPIAS_FUERA_GUARDAR:-192}"     # cuántas se conservan fuera: 192 = 2 días a una cada 15 minutos

mkdir -p "$destino"
ultima=$(docker compose exec -T api sh -c 'ls /data/copias/hacienda-*.db 2>/dev/null | tail -n 1' </dev/null)
[ -n "$ultima" ] || { echo "ERROR: no hay copias en el volumen"; exit 1; }
nombre=$(basename "$ultima")
if [ -e "$destino/$nombre" ]; then
  echo "ya estaba fuera: $destino/$nombre"
  exit 0
fi

parcial="$destino/$nombre.parcial"
trap 'rm -f "$parcial"' EXIT               # si algo falla, no queda una copia a medias con nombre de buena
docker compose exec -T api cat "$ultima" </dev/null > "$parcial"
python3 app/src/07-Agencia-tributaria/copia_seguridad.py verificar "$parcial" >/dev/null
mv "$parcial" "$destino/$nombre"

ls -1r "$destino"/hacienda-*.db | tail -n +"$((guardar + 1))" | while read -r vieja; do rm -f "$vieja"; done
echo "copia fuera del volumen: $destino/$nombre"
