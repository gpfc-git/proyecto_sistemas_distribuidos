#!/usr/bin/env bash
# Copia de seguridad del SQLite de la Aseguradora (hito S9). Dueño: Iván.
# Uso: app/src/10-Aseguradore-de-salud/copia.sh      (desde cron, cada hora)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../../.." && pwd)"        # raíz del repo, esté donde esté el script
DESTINO="${COPIAS_DIR:-$HOME/copias}"                 # fuera del contenedor y del volumen
GUARDAR="${COPIAS_GUARDAR:-48}"                       # cuántas copias se conservan (48 = 2 días)
FECHA="$(date +%Y%m%d-%H%M%S)"
NOMBRE="aseguradora-$FECHA.db"

cd "$REPO"
mkdir -p "$DESTINO"

# --- 2. Copia coherente DENTRO del contenedor (API de copia de SQLite) ---

TMP="/data/copia-en-curso.db"
docker compose exec -T --index 1 api python - "$TMP" <<'PY'
import os, sqlite3, sys
destino = sys.argv[1]
if os.path.exists(destino):
    os.remove(destino)                      # restos de una copia anterior que falló
origen = sqlite3.connect("/data/servicio.db", timeout=30)
copia = sqlite3.connect(destino)
origen.backup(copia)                        # copia coherente aunque las réplicas estén escribiendo
copia.execute("PRAGMA journal_mode=DELETE") # la copia, en un solo fichero (sin -wal ni -shm)
copia.close()
origen.close()
PY

# --- 3. Sacarla FUERA del contenedor, a $DESTINO ---
docker compose cp --index 1 "api:$TMP" "$DESTINO/$NOMBRE.parcial"
docker compose exec -T --index 1 api rm -f "$TMP"

# --- 4. Comprobar la copia, darle su nombre y borrar las antiguas ---
python3 - "$DESTINO/$NOMBRE.parcial" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
estado = c.execute("PRAGMA integrity_check").fetchone()[0]
siniestros = c.execute("SELECT COUNT(*) FROM siniestros").fetchone()[0]
c.close()
if estado != "ok":
    sys.exit(f"copia dañada: {estado}")
print(f"copia comprobada: {siniestros} siniestros")
PY
mv "$DESTINO/$NOMBRE.parcial" "$DESTINO/$NOMBRE"

ls -1t "$DESTINO"/aseguradora-*.db | tail -n +"$((GUARDAR + 1))" | while read -r vieja; do rm -f "$vieja"; done
find "$DESTINO" -name '*.parcial' -mmin +120 -delete

echo "$(date '+%F %T') copia hecha: $DESTINO/$NOMBRE"