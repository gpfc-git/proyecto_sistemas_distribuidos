#!/bin/sh
# Despliegue sin cortes, réplica a réplica (e07 · Hacienda P05). En la EC2, desde la raíz del repo y después de git pull:
#   sh app/src/07-Agencia-tributaria/operacion/desplegar.sh
# Por cada réplica vieja: arranca una nueva con la imagen recién construida, espera a que esté (healthy),
# la mete en nginx, para la vieja (SIGTERM: termina lo que tiene en curso) y la saca de nginx.
# Si una nueva no llega a (healthy), la quita y para: las viejas siguen atendiendo.
set -eu
cd "$(git rev-parse --show-toplevel)"

recargar_nginx() { docker compose exec -T lb nginx -s reload; }   # nginx resuelve «api» al recargar

docker compose build api
viejas=$(docker compose ps -q api)
[ -n "$viejas" ] || { echo "no hay réplicas en marcha: usa docker compose up -d"; exit 1; }

for vieja in $viejas; do
  antes=$(docker compose ps -q api)
  docker compose up -d --no-deps --no-recreate --scale api=$(($(echo "$antes" | wc -l) + 1)) api
  nueva=$(docker compose ps -q api | grep -vxF "$antes")
  echo "réplica nueva $(docker inspect -f '{{.Name}}' "$nueva"); esperando a que esté sana..."
  for _ in $(seq 45); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$nueva")" = healthy ] && break
    sleep 2
  done
  if [ "$(docker inspect -f '{{.State.Health.Status}}' "$nueva")" != healthy ]; then
    echo "ERROR: la réplica nueva no está sana en 90 s; la quito y dejo la versión anterior"
    docker logs --tail 30 "$nueva"
    docker rm -f "$nueva" >/dev/null
    exit 1
  fi
  recargar_nginx
  echo "parando la réplica vieja $(docker inspect -f '{{.Name}}' "$vieja")"
  docker stop -t 20 "$vieja" >/dev/null
  docker rm "$vieja" >/dev/null
  recargar_nginx
done
docker compose ps
