# P08 · Ensayo y despliegue

## Preparación

La entrega de P08 quedó desplegada en `297e695`. El inventario, las sondas propias y el rollback previo se describen en el [cierre PE3](CIERRE_PE3.md) y en la [PR #129](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/129). Hospital y Notificaciones permanecen desactivados.

Usad una revisión autorizada y verificad el hash y el estado del árbol. El ensayo local usa datos sintéticos y simula Identidad en las pruebas autenticadas. Para la máquina del profesor, confirmad antes la revisión, el acceso, la URL de la máquina y los acuerdos con P01, P02 y P06.

Preparad la candidata desde `origin/main` con las PR #63, #73, #79, #91 y #92 incorporadas. Elegid el SHA aprobado para la entrega. La [sección de evidencias](EVIDENCIAS.md#candidata-local-del-15-de-diciembre-de-2026) recoge los ensayos vigentes, incluido el efecto de la contención SQLite sobre el plazo medido desde HTTP.

El cambio de Jorge (`703d513`), incorporado a `main` por la PR #66, registra `http://74.148.49.226` para `emergencias` en `ciudad.json`. Antes del despliegue, verificad la conectividad desde la red autorizada de la ciudad. Los comandos para verificar desde esa red y ensayar las tres preguntas del profesor están en [DEMO_PRO.md](DEMO_PRO.md). La demostración de 500 avisos se ejecuta en local. El profesor dirige las pruebas de carga y caos en la ciudad.

Preparad un archivo privado fuera del checkout, con permisos `0600`. El override sustituye el `env_file` de la plantilla por `P08_ENV_FILE` y exige `SERVICIO_CLAVE` en la configuración privada. El archivo debe definir estas variables.

| Variable | Valor o procedencia |
| --- | --- |
| `SERVICIO`, `PAREJA`, `DOMINIO_CARPETA` | `emergencias`, `P08`, `11-Centro-de-emergencias-112` |
| `VERSION` | SHA de la revisión aprobada para el despliegue |
| `SERVICIO_USUARIO` | `servicio-emergencias` |
| `SERVICIO_CLAVE` | Credencial privada de P01. Usad una clave sintética para el ensayo aislado. |
| `IDENTIDAD_URL` | HTTPS obligatorio con el mismo host y puerto de la entrada `identidad` de `ciudad.json`. Omitid la variable para usar esa entrada. |
| `P08_CIUDAD_FILE` | Ruta al catálogo autorizado, legible por el usuario del contenedor y sin secretos. Compose lo monta en solo lectura y fija `CIUDAD_JSON=/app/ciudad.json` en los tres servicios. Por defecto usa `./ciudad.json`. En el ensayo, montad un catálogo sintético. |
| `URL_HOSPITAL`, `URL_NOTIFICACIONES` | Omitid la variable para usar la base de `ciudad.json`. Si la definís, conservad la autoridad publicada, incluido el puerto explícito, y evitad la barra final. Podéis usar HTTPS cuando se publica HTTP. Si se publica HTTPS, HTTPS es obligatorio. Un valor explícitamente vacío deshabilita la dependencia. |

Usad Docker Compose con soporte de `!override` para sustituir la lista de archivos de entorno. El override conserva las dos réplicas, nginx en el puerto 80 y el volumen `datos`, compartido por API, worker y vigilante como `/data/servicio.db`. El panel se monta desde `web:app` sobre el cargador común. [Referencia de merge de Docker Compose](https://docs.docker.com/reference/compose-file/merge/#replace-value)

**Arrancad siempre P08 con `compose.yaml` y `compose.p08.yaml` juntos.** El override ejecuta `web:app --lifespan on` en ambas réplicas. Este punto de entrada comprueba la configuración e inicia el emisor de P08, que aplica la política de destinos a cada fila pendiente. El worker usa `operacion worker` y comprueba Identidad y Hospital antes de solicitar un token o consultar camas. Un destino rechazado deja el incidente o el evento pendiente para reintento.

El override fija nginx en `1.27.5-alpine` y monta `nginx.p08.conf` en solo lectura. El grupo `p08_api` conserva `least_conn` y refresca las IP del alias `api` con el DNS Docker y una zona compartida. Ya con un fallo, un destino deja de seleccionarse durante su ventana de cinco segundos, siempre que haya alternativas. Cada conexión dispone de 300 ms y se permite iniciar hasta dos intentos en la ventana de un segundo. Se mantienen los timeouts de lectura ordinarios de 2 s y 5 s. Ante un 502/504 temprano de nginx, solo GET y HEAD reciben una selección independiente del grupo compartido, con DNS y espera propios. Los 502/504 devueltos por la aplicación se conservan. POST mantiene la política ordinaria de nginx y la clave idempotente. Validad los [ensayos de alta disponibilidad](DEMO_PRO.md#validación-de-alta-disponibilidad-de-nginx) antes de proponer un despliegue.

El arranque directo con el `CMD` base activa el emisor común y la autenticación común de auditoría y eventos. Usad `app.src.11-Centro-de-emergencias-112.web:app` con el ciclo de vida habilitado si arrancáis fuera de Compose.

HTTP es una excepción del entorno académico para Hospital y Notificaciones cuando el catálogo lo publica. HTTP transmite sin cifrar el token Bearer y el contenido de la petición. El cliente de salida de P08 verifica el certificado y el nombre del servidor en HTTPS. El worker, el outbox, la emisión de tokens y la consulta JWKS usan conexiones directas con `trust_env=False` y dejan las redirecciones sin seguir. Las conexiones ignoran `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` y sus variantes en minúsculas. En cada proceso Uvicorn, incidentes, panel, auditoría y eventos comparten una caché JWKS.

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

Para el ensayo local, usad un proyecto independiente con red interna, una base vacía y un catálogo sintético. Por ejemplo, definid `identidad` como `https://identidad.invalid`, `hospital` como `http://hospital.invalid` y `notificaciones` como `http://notificaciones.invalid`. Arrancad `api worker-p08 vigilante-p08` con `--wait` y comprobad `/salud/listo` dentro de cada réplica. Las pruebas autenticadas en memoria simulan la emisión del token y JWKS. El simulador HTTP del perfil `dev` de la plantilla no satisface la configuración de Identidad de P08. Con datos ya persistidos, preservad el volumen al actualizar los contenedores.

Con un archivo exclusivamente sintético, `p08 config --format json` permite comprobar `services.api.command`, `services.api.deploy.replicas` y `services.worker-p08.command`. La salida completa incluye los valores del entorno. Repetid el arranque con un catálogo sintético que publique Hospital y Notificaciones en HTTPS. Para comprobar el rechazo, usad proyectos aislados con `URL_NOTIFICACIONES=http://notificaciones.invalid` sobre el catálogo HTTPS, o con una `IDENTIDAD_URL` HTTP, de otro host o de otro puerto. Revisad los logs de ambas réplicas. Las comprobaciones de salud solo requieren la API y SQLite.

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

## Diagnóstico de Azure y preparación de la siguiente revisión

Desde la raíz del árbol local, el diagnóstico usa SSH con la clave de Miguel y la entrada Ed25519 previamente verificada en `known_hosts`. Introducid la frase de paso en el prompt local de SSH o cargad la clave en el agente local con `ssh-add ~/.ssh/p08_azure_miguel_nueva`. El script consulta el host, Docker, SQLite en modo lectura y las rutas locales de P08. Muestra salud por réplica, estado y reinicios de los procesos, métricas RED y recuentos de logs. Panel y auditoría anónimos deben devolver `401`. Un `200` de `/salud/listo` acredita que esa réplica responde con SQLite disponible. La autenticación real con P01 se comprueba en un ensayo autorizado separado.

```bash
ssh -T -o StrictHostKeyChecking=yes -o HostKeyAlgorithms=ssh-ed25519 \
  -o IdentitiesOnly=yes -i ~/.ssh/p08_azure_miguel_nueva \
  miguel@74.148.49.226 bash -s \
  < app/src/11-Centro-de-emergencias-112/pruebas/diagnostico_azure.sh
```

Comparad el SHA del checkout, los IDs de imagen de los cuatro contenedores, `revision_oci` y la versión de `/info`. Si la imagen carece de etiqueta de revisión, registrad su ID y contrastadlo con el registro del build. `VERSION` por sí sola es un valor de configuración. Para una candidata futura, fijad `VERSION` al SHA del checkout limpio y construid con `docker build --label "org.opencontainers.image.revision=$sha" -t "ciudad-emergencias:$sha" .`, con `sha=$(git rev-parse HEAD)`. El arranque de esa imagen usa `p08 up --no-build`.

Definid `URL_HOSPITAL=` y `URL_NOTIFICACIONES=` explícitamente mientras estén desactivados, también si se carga `CIUDAD_JSON`. La credencial privada vigente superó la [validación de P01 desde Azure](EVIDENCIAS.md#cierre-del-despliegue-en-azure) el 16/12. El contrato de evento con P02 está confirmado y el ensayo real queda pendiente de autorización. Mantened también `P08_AVISOS_HOSPITAL=0`. P06 permanece desactivado hasta confirmar la revisión servida, el canal protegido y el ensayo autorizado de camas y avisos.

Para desplegar tras la revisión y aprobación de Jorge y Miguel:

1. Sincronizar la rama con `origin/main`, revisar los cambios de terceros y repetir primero las pruebas `test_e11_*` y después la suite general sobre la revisión candidata. Registrar el SHA aprobado.
2. En un checkout separado, comprobar `p08 config --quiet` con el entorno privado de permisos `0600`. Validar con SQLite temporal, destinos vacíos y mocks. Construir y etiquetar la imagen candidata manteniendo la imagen desplegada disponible. Usar un nombre de proyecto, red, volumen y puerto independientes en el ensayo.
3. Antes de tocar el servicio, registrar el estado con el diagnóstico, preparar y verificar una copia consistente de SQLite con la API de backup de SQLite y confirmar el espacio disponible. Conservar el volumen `datos` y la configuración conocida de la revisión anterior.
4. Acordar la ventana y el procedimiento de sustitución de las réplicas con Jorge. La configuración actual de Compose no garantiza actualización sin cortes de todas las réplicas. Ensayar antes la transición, incluida la resolución por nginx tras el cambio de contenedores. Si no se acredita continuidad, mantener la versión operativa hasta una ventana autorizada.
5. Tras aplicar la revisión aprobada, verificar las dos réplicas, nginx, worker, vigilante, el hash efectivo, ambas rutas de salud y la persistencia. Revisar recuentos del outbox y logs resumidos. Si falla la verificación, volver a la imagen anterior con el mismo volumen. Probar autenticación real únicamente con credenciales privadas de prueba y autorización expresa, a través de HTTPS o del canal protegido acordado.

## Copia y restauración de SQLite

Ejecutad primero el ensayo con datos sintéticos desde la raíz. Crea su propio directorio temporal y restaura sobre una base independiente. Comprueba los commits del WAL con un lector abierto y excluye una escritura sin commit. [API de copia de SQLite](https://www.sqlite.org/backup.html)

```bash
p=app/src/11-Centro-de-emergencias-112/pruebas
python3 -B "$p/ensayar_restauracion.py"
```

En un entorno autorizado, identificad `DB_RUTA` de la API y su volumen. Reservad espacio en un directorio privado fuera del checkout y del volumen activo. El proceso de copia requiere acceso a la base y sus ficheros WAL en el mismo host. Usad una ruta nueva para cada copia y un directorio distinto para la restauración de prueba.

```bash
python3 -B "$p/copia_sqlite.py" "$base_activa" "$copia_nueva"
python3 -B "$p/copia_sqlite.py" "$copia_nueva" "$base_restaurada"
```

La utilidad abre el origen en modo lectura, verifica integridad, claves foráneas y cola de incidentes pendientes, y publica un único archivo privado. Si falla, conservad la última copia verificada y revisad el espacio y el error antes de reintentar. Registrad hora, SHA, resultado y suma de comprobación de la copia en el inventario privado del equipo.

Arrancad la revisión correspondiente sobre la base restaurada, en un proyecto y volumen independientes, con las dependencias externas desactivadas o simuladas. Verificad salud, auditoría, un reenvío idempotente y recuperación de reservas. Contrastad el outbox antes de habilitar envíos. Una restauración recupera los commits contenidos en la copia. Los posteriores exigen reconciliar altas y efectos externos, en particular los avisos ya aceptados por P02. Un reemplazo del volumen en producción requiere ventana autorizada, detener escritores y conservar el volumen anterior para reversión.

## Prueba conjunta con Hospital

El [acuerdo P06](INTERFACES.md#acuerdo-actualizado-con-p06-hospital) cubre lectura de camas y registro de un aviso de asignación. Hospital se encarga de los ingresos. Antes de contactar con P06, confirmad la autoridad HTTPS publicada o autorizada en el catálogo, la revisión del receptor, que ambas rutas aceptan `servicio-emergencias`, los acuses y la ventana del ensayo.

1. Preparad un P08 aislado con SQLite temporal, datos sintéticos y una base HTTPS de Hospital verificada. Tras confirmar destino y autorización, comprobad `GET /v1/camas` y su mapa de camas libres por planta. Separad el token y las cabeceras de autorización de las evidencias.
2. En ese proyecto de ensayo, configurad `P08_AVISOS_HOSPITAL=1` en el mismo archivo privado que leen el worker y las API. La opción habilita el encolado de nuevos avisos y la entrega de los pendientes de Hospital. Revisad la cola antes de habilitarla en cualquier entorno con datos persistidos.
3. Generad el aviso del incidente sintético mediante una confirmación acordada o simulada explícitamente en el ensayo. Si la confirmación es simulada, el resultado solo acredita el transporte y la recepción del aviso. Repetid exactamente el sobre y su `Idempotency-Key`. Contrastad los dos acuses y pedid al equipo P06 confirmar una sola fila con ese ID y que el aviso y su repetición dejan iguales los recuentos de ingresos y camas. Guardad la revisión servida, los códigos, los acuses saneados y el recuento.
4. Para acreditar un ingreso, coordinad una operación separada con personal de P06, un paciente sintético previamente registrado y una clave de idempotencia estable. Repetid con la misma identidad, clave y cuerpo. Conservad el mismo ID de ingreso y la correlación de ensayo con el incidente. La automatización de esa confirmación hacia P08 queda pendiente.

## Prueba conjunta de Notificaciones

El ensayo protegido descrito aquí requiere un entorno autorizado y aislado, una base temporal, una credencial privada de servicio emitida por P01 y aceptada por P02, y una base HTTPS autorizada de P02 con certificado verificable. La consulta autenticada del buzón también requiere HTTPS. Conservad `URL_NOTIFICACIONES=` en el despliegue actual hasta que se autorice habilitarla.

1. Acordad con P02 una cuenta de prueba, `usuario-1` o `usuario-2`, y el valor exacto de su `sub` para `datos.llamante`. Pactad el plazo en que el aviso debe aparecer en el buzón. Obtened el token de servicio por HTTPS con la credencial privada de prueba. El titular de la cuenta consulta el buzón con su propia sesión de prueba.
2. Cread un incidente sintético en el P08 aislado con la cuenta elegida. Simulad una confirmación de asignación de Hospital con una referencia sintética para que el worker genere el aviso por su ruta normal. Capturad en el outbox los campos del [contrato](INTERFACES.md#acuerdo-con-p02-notificaciones) antes de habilitar el envío. Usad, por ejemplo, gravedad `3` para comprobar que llega como entero `3` y que la prioridad sigue siendo `alta`. Comprobad que `fecha` está presente y se puede interpretar como ISO 8601. Si se repite el ensayo con gravedad `5`, usad un incidente y un ID nuevos.
3. Enviad el evento generado a la URL HTTPS de P02. Observad HTTP 200 con `estado: procesado`. Reenviad el mismo cuerpo, incluido el ID y la fecha, con la misma `Idempotency-Key`. Esperad HTTP 200 con `estado: repetido`. El outbox ya habrá marcado la fila como enviada tras el primer 200. Haced la repetición explícita con el cliente de prueba por HTTPS, sin editar la fila.
4. Compartid con P02 y con el titular de la cuenta únicamente el ID del evento. Pedid al titular que consulte `GET /v1/buzon/{usuario}` por HTTPS y confirme una sola entrada de prioridad `alta` tras ambos envíos. Si el buzón muestra la referencia del incidente, P02 puede correlacionarla con el ID del evento. Comprobad el recuento al final del plazo acordado.
5. Con IDs distintos del caso positivo, enviad por HTTPS una copia sintética sin `fecha` con un token válido y esperad HTTP 400. Enviad una copia válida sin autenticación y esperad HTTP 401. Confirmad que estos casos no generan avisos. Registrad los códigos, los estados de los acuses positivos, los IDs y el recuento final. Excluid credenciales y cabeceras de autorización de las evidencias.

### Transporte compatible

P01 ya publica HTTPS. P02 podría mantener el contrato de `POST /v1/eventos` mediante HTTPS en el receptor o con un proxy inverso con TLS hasta el receptor que valida el Bearer. Un proxy HTTPS con reenvío HTTP a la IP pública dejaría el token expuesto en el segundo tramo. Para usar otro host o puerto, el catálogo autorizado debe recoger esa dirección. P02 aún debe confirmar si puede ofrecer un transporte cifrado. [RFC 6750, protección del Bearer](https://www.rfc-editor.org/rfc/rfc6750.html#section-5.2) · [Caddy, transporte al receptor](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#the-http-transport)

## Comprobaciones de la candidata

Antes de solicitar una ventana, ejecutad [la demo Docker aislada](DEMO_PRO.md#continuidad-reinicio-y-restauración-locales) y el ensayo de restauración. En producción, haced el backup con la API de SQLite y conservad tanto el volumen activo como el archivo privado aprobado. Verificad el SHA de la imagen real, las dos réplicas, worker, vigilante, nginx, los cuatro endpoints y la presencia de los IDs de la copia en el volumen activo. Si falla la verificación, volved a la imagen anterior conservando el volumen. Restaurar una copia es una operación separada que requiere reconciliar eventos aceptados después del punto de copia.

La candidata excluye del lote de outbox los destinos desactivados o no autorizados. Sus filas deben seguir pendientes con el mismo ID. El contador de pendientes del servicio puede incluirlas. Si se autoriza más adelante activar una dependencia, revisad antes esos pendientes para distinguir un ensayo aislado de los avisos legítimos de producción. Conservad las variables de Hospital y Notificaciones vacías hasta esa autorización.
