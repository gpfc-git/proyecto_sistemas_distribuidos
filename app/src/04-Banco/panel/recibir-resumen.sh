#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin LC_ALL=C
umask 077
[[ $SSH_ORIGINAL_COMMAND == p04-resumen ]] || exit 64
cd /opt/banco-panel/publish
exec 8>origen.lock
flock -n 8 || exit 75
tmp=$(mktemp .origen.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
while IFS= read -r -t 12 -n 32768 linea; do
    (( ${#linea} < 32768 )) || exit 65
    [[ $linea == '{'*'}' ]] || exit 65
    printf '%s\n' "$linea" >"$tmp"
    mv -Tf -- "$tmp" origen.json
done
