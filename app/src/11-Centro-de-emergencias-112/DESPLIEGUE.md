# P08 · Ensayo y despliegue

## Preparación

Usad una revisión autorizada que incluya `e12/integracion-final`. Verificad el hash y que el árbol esté limpio. El ensayo local usa Identidad falsa y datos sintéticos. Para la máquina del profesor, confirmad antes la revisión, el acceso, la URL de la máquina y los acuerdos con P01, P02 y P06.

Para la entrega de estabilización, seleccionad la revisión aprobada de `e12/estabilizacion-final`. En el ensayo local de Fase 5 se validaron otra vez las dos réplicas, worker y vigilante, y la persistencia tras reiniciar ambos procesos. El escalado local de un crítico se registró a 2,0574 s desde `creado`. Los ensayos de carga aún muestran incumplimientos desde HTTP con un escritor SQLite retenido. Consultad [EVIDENCIAS.md](EVIDENCIAS.md#fase-5--estabilización-final).

Antes del despliegue, Miguel debe confirmar la IP real alcanzable desde la red de la ciudad y la URL base con su esquema y puerto. En la copia revisada, `ciudad.json` mantiene `emergencias` como `http://<IP_EMERGENCIAS>`. Los comandos para verificar desde esa red y ensayar las tres preguntas del profesor están en [DEMO_PRO.md](DEMO_PRO.md). La demostración de 500 avisos se ejecuta en local hasta que el profesor y Miguel autoricen la prueba de carga en producción.

Preparad un archivo privado fuera del checkout, con permisos `0600`. El override sustituye el `env_file` de la plantilla por `P08_ENV_FILE` y exige `SERVICIO_CLAVE` en la configuración privada. El archivo debe definir estas variables.

| Variable | Valor o procedencia |
| --- | --- |
| `SERVICIO`, `PAREJA`, `DOMINIO_CARPETA` | `emergencias`, `P08`, `11-Centro-de-emergencias-112` |
| `VERSION` | Revisión o identificador de la entrega |
| `SERVICIO_USUARIO` | `servicio-emergencias` |
| `SERVICIO_CLAVE` | Credencial privada de P01. En el ensayo local, la credencial sintética de Identidad falsa. |
| `IDENTIDAD_URL` | URL autorizada de P01. En el ensayo local, `http://identidad-falsa:9000`. |
| `URL_HOSPITAL`, `URL_NOTIFICACIONES` | URLs autorizadas o vacías en el ensayo sin dependencias. |

Usad Docker Compose con soporte de `!override` para sustituir la lista de archivos de entorno. El override conserva las dos réplicas, nginx en el puerto 80 y el volumen `datos`, compartido por API, worker y vigilante como `/data/servicio.db`. El panel se monta desde `web:app` sobre el cargador común. [Referencia de merge de Docker Compose](https://docs.docker.com/reference/compose-file/merge/#replace-value)

## Comandos desde la raíz del checkout

Con las dependencias de `requirements.txt` instaladas, podéis verificar la entrega con `python3 -B -m pytest -q tests/test_e11_*.py`.

```bash
git status --short --branch
git rev-parse HEAD
export P08_ENV_FILE=/ruta/privada/p08.env
p08() {
  docker compose --env-file "$P08_ENV_FILE" -p p08 \
    -f compose.yaml -f app/src/11-Centro-de-emergencias-112/compose.p08.yaml "$@"
}
p08 config --quiet
p08 up -d --build --wait --wait-timeout 120
p08 ps
curl -fsS http://127.0.0.1/salud/vivo
curl -fsS http://127.0.0.1/salud/listo
curl -fsS http://127.0.0.1/info
curl -fsS http://127.0.0.1/metricas
```

Para el ensayo local, ejecutad `p08 --profile dev config --quiet` y `p08 --profile dev up -d --build --wait --wait-timeout 120` con el entorno sintético. El perfil enciende Identidad falsa y publica el puerto 9000. Usad el perfil sin `dev` en la máquina del profesor, con las URLs y la credencial de la ciudad. Todos los comandos deben usar el mismo nombre de proyecto y archivo privado. Con datos ya persistidos, preservad el volumen al actualizar los contenedores.

Para la verificación autenticada, obtened por el canal autorizado un token ciudadano de prueba y uno de inspector. Con los tokens de prueba en `TOKEN_CIUDADANO` y `TOKEN_INSPECTOR`, estos comandos comprueban las rutas de dominio. Usad una clave nueva por prueba y mantened esa misma clave en cualquier repetición de la petición.

```bash
CLAVE_PRUEBA="ensayo-sintetico-$(date +%s)"
curl -fsS http://127.0.0.1/v1/incidentes \
  -H "Authorization: Bearer $TOKEN_CIUDADANO" -H "Idempotency-Key: $CLAVE_PRUEBA" \
  -H 'Content-Type: application/json' \
  --data '{"ubicacion":"Sector ficticio","gravedad":5,"descripcion":"Ensayo autorizado"}'
```

Guardad el `id` devuelto en `INCIDENTE_ID` y completad las comprobaciones.

```bash
curl -fsS -H "Authorization: Bearer $TOKEN_CIUDADANO" "http://127.0.0.1/v1/incidentes/$INCIDENTE_ID"
curl -fsS -H "Authorization: Bearer $TOKEN_INSPECTOR" http://127.0.0.1/v1/panel
curl -fsS -H "Authorization: Bearer $TOKEN_INSPECTOR" http://127.0.0.1/v1/auditoria
p08 logs --tail 50 worker-p08 vigilante-p08
```

Comprobad `recibidos = asignados + pendientes + cerrados`. Verificad el reinicio y la recuperación durante el ensayo autorizado, y guardad el estado de Compose, el panel, métricas y logs con IDs sintéticos y sin credenciales. Medid el plazo individual desde HTTP y desde la persistencia. El registro local del vigilante conserva el incidente y deja evidencia. El profesor debe confirmar qué acredita el escalado operativo. La validación en la máquina del profesor queda pendiente.

## Verificación local de la rama conjunta

El proyecto aislado `p08-fase3-local` arrancó dos réplicas API saludables, nginx, Identidad falsa, worker y vigilante. Por nginx se verificaron las ocho rutas anteriores. La repetición del alta devolvió el mismo ID. Con la primera réplica parada, la segunda sostuvo la consulta `200` y un alta nueva `201`. Tras recuperarla, ambas leyeron los mismos dos incidentes y la misma marca crítica en `/data/servicio.db`. El worker y el vigilante volvieron a quedar operativos automáticamente tras enviar `SIGTERM` dentro de sus contenedores. El ensayo local conserva el volumen de validación y no interviene en los proyectos Docker ajenos. Los resultados detallados están en [EVIDENCIAS.md](EVIDENCIAS.md).

La imagen del código final se reconstruyó desde `git archive d613226`. Compose leyó el archivo privado a través de `P08_ENV_FILE` y entregó las variables verificadas a las dos réplicas, al worker y al vigilante. `config --quiet` rechazó el entorno de prueba sin `SERVICIO_CLAVE`. La recreación de los contenedores preservó los dos incidentes, visibles por el panel y la auditoría a través de nginx.
