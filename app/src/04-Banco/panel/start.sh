set -eu
cd /opt/banco-panel
test ! -e /opt/banco-respaldo/ACTIVO
docker run --pull=never -d --name p04-panel-lector --restart unless-stopped --read-only --network none --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges=true --log-opt max-size=1m --log-opt max-file=2 --no-healthcheck \
  -v "$PWD/data:/code:ro" -v "$PWD/publish:/publish:rw" -v /opt/banco-respaldo/datos:/state:ro -v /opt/banco-respaldo/sesiones:/sessions:ro \
  --entrypoint python ciudad-banco:v1 -IBu /code/private_reader.py
docker run --pull=never -d --name p04-panel-web --restart unless-stopped --read-only --network host --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges=true --log-opt max-size=1m --log-opt max-file=2 --no-healthcheck \
  -v "$PWD/web:/code:ro" -v "$PWD/publish:/publish:ro" --entrypoint python ciudad-banco:v1 -IBu /code/host.py
