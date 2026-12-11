# P08 · Integración y operación del 112

Esta página conserva el registro de la primera integración de Miguel. La rama conjunta lleva las tres suites `test_e11_*_miguel.py` a `pruebas/` del P08, aplica la propuesta de payload de P02 al callback y distingue contención transitoria de otros fallos. Para el arranque en la rama conjunta y los resultados actuales, consultad [DESPLIEGUE.md](DESPLIEGUE.md) y [EVIDENCIAS.md](EVIDENCIAS.md).

El equipo 12 (P08) usa `app/src/11-Centro-de-emergencias-112/`. E11 se conserva en las tres pruebas anteriores siguiendo CONTRIBUTING. En la rama local, `224cbf6` protege los siete archivos iniciales. `e8fdd39` incorpora `origin/main` en `3a7b278`. `0ed391d` incorpora `origin/e12/jorge-backend` en `7610923`, que incluye el backend `be0c71a`. Ambas fusiones fueron limpias.

## Interfaces en producción

| Entrada | Comportamiento |
| --- | --- |
| `worker.procesar_siguiente(asignar=integraciones.asignar) -> bool` | Llama a `cola.reservar(duracion_s=6)`. Jorge controla prioridad, FIFO, reserva atómica y recuperación al vencer. Tras cerrar esa transacción, el worker llama al adaptador con una `Reserva`. Devuelve si tomó trabajo. |
| `integraciones.asignar(incidente: cola.Reserva) -> ResultadoAsignacion` | Consulta `GET /v1/camas` con un intento, plazo HTTP de 2 s y cliente común. Retorna pendiente o fallo controlado con su motivo. El resultado tipado admite asignado con una referencia confirmada para cuando P06 autorice ese efecto. |
| `cola.confirmar_asignacion(reserva, persistir_local=integraciones.persistir_aviso_asignacion)` | El worker confirma solo con resultado asignado y referencia. El callback recibe la conexión vigente y encola el evento en la misma transacción. La cola rechaza tanto el cambio como el callback para una reserva obsoleta. Un fallo del callback revierte ambas escrituras y el worker intenta reprogramar. |
| `cola.reprogramar(reserva, demora_s=...)` | Aplaza los pendientes y fallos con esperas de 1, 2, 4, 8, 16, 32 y como máximo 60 s. Si SQLite impide liberar la reserva, su vencimiento permite recuperarla. Una réplica nunca libera la reserva de otra. |
| `vigilante.revisar_criticos() -> list[str]` | Usa `cola.escalar_criticos(anticipacion_s=2, limite=100)`. Su proceso sondea cada 100 ms y sigue drenando si llena el lote. El núcleo persiste la marca única aunque haya reserva o demora. Los logs identifican el incidente y la duración del lote. |
| `panel.leer_estadisticas() -> EstadisticasPanel` | Una consulta de SQLite agrupa por gravedad. Los abiertos excluyen cerrados y los pendientes son los recibidos, como en la auditoría. La media incluye solo asignaciones con timestamp, también si se cerraron después. La respuesta rellena niveles ausentes con cero y usa `null` en la media sin observaciones. |
| `web:app` | Usa el cargador y ciclo de vida comunes. Monta el panel una vez sobre la aplicación y reutiliza la autorización y los errores de P08. La API y el outbox comunes siguen disponibles. |
| `operacion` | Arranca el worker o el vigilante, inicializa el esquema, usa la misma DB y captura SIGTERM/SIGINT. Deja acabar la operación corriente al apagar. El outbox sigue en el lifespan común de las réplicas web. |

Se conserva el código de Jorge. Si el equipo quiere montar el panel en `app.main:app`, coordinar el siguiente cambio con Jorge: importar `crear_router_panel` y `leer_estadisticas` en `dominio.py` y montarlo en su router padre. En esa variante, el router de Miguel debe declarar `/panel` porque el padre ya lleva `/v1`, y se retiraría el montaje de `web.py`. El arranque actual hace innecesaria esa edición.

## Hospital, avisos e identidad

- **P06.** La ficha documenta camas por planta y el esquema deja el objeto abierto. El adaptador valida provisionalmente un mapa planta → cantidad no negativa. Confirmar forma, permisos y semántica. El POST de ingreso requiere paciente, motivo, Idempotency-Key y rol profesional. El dueño de la reserva identifica al creador del aviso. Para una admisión autorizada falta acordar la referencia y el mecanismo de identidad. Debe usarse una clave estable por incidente y cuerpo entre reservas y reinicios, incluso si se pierde el acuse. Las camas libres mantienen el incidente pendiente.
- **P02.** La vía integrada es `incidente.asignado` hacia `/v1/eventos`. Se prepara el mínimo provisional `incidente_id` y `gravedad`. El llamante y prioridad alta de INTERFACES.md siguen siendo una propuesta. Antes de habilitar una admisión real, confirmar destinatario, resolución de identidad, campos y prioridad alta o 112. Acordar también quién avisa si P06 consume el evento.
- **Entrega.** La transición condicional evita generar otro evento desde una reserva obsoleta. El outbox persiste ID y cuerpo y usa ese ID como clave de idempotencia. Procesos comunes distintos pueden enviar la misma fila. El receptor deduplica por ID en la transacción del efecto. Una prueba pierde el acuse después de aplicar el efecto y verifica una única aplicación. Reclamar filas con caducidad para reducir envíos redundantes requeriría aprobación del mantenedor del outbox.
- **P01.** Usar `SERVICIO=emergencias`, `SERVICIO_USUARIO=servicio-emergencias` y rol servicio. Entregar `SERVICIO_CLAVE` por configuración privada. Confirmar URL de Identidad y mecanismo de rotación. Las pruebas reutilizan la identidad falsa, RS256 y JWKS con credenciales exclusivamente sintéticas. La API acepta JWT válidos con claves conocidas durante una caída; emitir un token nuevo depende de P01.
- **Plazo de red.** El trabajador consulta Hospital una vez por intento. El plazo de 2 s es por fase HTTP y se puede sumar una llamada a P01 y espera por el cerrojo del token. Los 6 s de reserva son un plazo de recuperación, no una garantía de red. El vigilante sigue avanzando independientemente de Hospital mientras SQLite permita escribir.

## Evidencia del plazo crítico

Con cuatro altas HTTP sintéticas, dos vigilantes concurrentes y Hospital bloqueado en un mock, se observaron 3,070, 3,059, 3,048 y 3,038 s desde antes de cada POST hasta su marca persistida. Se conservó el estado recibido y quedó una marca por incidente. La prueba de reinicio usó procesos reales. El segundo arranque preservó la marca anterior y escaló el siguiente incidente.

La prueba de contención prepara un crítico con 4,9 s de antigüedad, mantiene un escritor SQLite durante 250 ms y lanza el vigilante mientras el candado está ocupado. La edad al escalar fue 5,256 s. Ejecutar `test_vigilante_real_bajo_hospital_lento_y_concurrencia` y `test_contencion_sqlite_impide_escalar_a_tiempo` con `pytest -s` para repetir las mediciones. La segunda reproduce un incumplimiento y usa una antigüedad preparatoria sintética. El busy timeout común permite esperar hasta 10 s. Jorge está revisando la contención. Acordar escrituras acotadas y repetir con dos réplicas y el tiempo desde la recepción HTTP hasta la escritura confirmada. El profesor debe confirmar qué intervención acredita el escalado local y cuándo corresponde 202 frente al 201 del contrato.

## Arranque y despliegue

Desde la raíz, con Python 3.12 y las dependencias de requirements.txt:

```sh
python -m pytest -q app/src/11-Centro-de-emergencias-112 tests/test_e11_*_miguel.py
python -m pytest -q
```

Resultados locales: 143 aprobadas tras fusionar y antes de integrar, 84 aprobadas en P08 tras integrar y 151 aprobadas en la suite general final, cero fallos finales. La advertencia de Starlette sobre TestClient sigue presente. No está disponible el script oficial de conformidad en la copia revisada.

Para arrancar manualmente en el Mac, ajustar en las tres terminales la misma DB_RUTA temporal, DOMINIO_CARPETA=11-Centro-de-emergencias-112, SERVICIO=emergencias, PAREJA=P08 y la identidad falsa y dependencias simuladas. El README común documenta el arranque de la identidad falsa.

```sh
python -m uvicorn app.src.11-Centro-de-emergencias-112.web:app --host 127.0.0.1 --port 8000
python -m app.src.11-Centro-de-emergencias-112.operacion worker
python -m app.src.11-Centro-de-emergencias-112.operacion vigilante
```

Docker no aparece instalado en este Mac. En un host con Docker Compose, el override propio mantiene dos réplicas, nginx en puerto 80, SQLite compartido y el healthcheck HTTP de la API. Añade worker y vigilante como procesos supervisados con reinicio automático y una gracia de apagado de 30 s. Sus contenedores deshabilitan el healthcheck HTTP heredado porque no sirven HTTP. Confirmar progreso operativo mediante logs y evidencia de cola. Antes de desplegar hace falta el entorno privado. Para montar ciudad.json en solo lectura, usar un override privado que monte el mismo archivo en api, worker-p08 y vigilante-p08 y configure CIUDAD_JSON con esa ruta interna. También se pueden trasladar sus URLs a IDENTIDAD_URL, URL_HOSPITAL y URL_NOTIFICACIONES en el entorno privado.

```sh
docker compose -f compose.yaml -f app/src/11-Centro-de-emergencias-112/compose.p08.yaml config --quiet
docker compose -f compose.yaml -f app/src/11-Centro-de-emergencias-112/compose.p08.yaml up -d --build
docker compose -f compose.yaml -f app/src/11-Centro-de-emergencias-112/compose.p08.yaml ps
curl -fsS http://localhost/salud/vivo
curl -fsS http://localhost/salud/listo
curl -fsS http://localhost/info
curl -fsS http://localhost/metricas
```

Añadir el override privado a todos los comandos cuando se use. Una vez autorizado SSH, verificar huella y revisión aprobada, desplegar y registrar el estado real de servicios. Probar panel con inspector, alta sintética, recreación de réplica y persistencia con entornos simulados. Guardar capturas sin credenciales. El workflow común usa Python 3.12, ejecuta pytest y construye Docker. Queda por ver su ejecución sobre la rama integrada. El límite de 20 rps y las métricas RED operan por proceso; nginx aplica su propio límite por IP. Cualquier límite agregado o ajuste de métricas requiere coordinación sobre el código común.

## Defensa

- **¿Por qué sigue pendiente con camas libres?** El GET describe disponibilidad observada. Solo una confirmación autorizada de P06 permite la transición.
- **¿Qué pasa si se pierde la respuesta de P02?** Reintenta el mismo cuerpo con el mismo ID. El receptor deduplica ese ID y una reserva obsoleta no genera otro evento.
- **¿El vigilante garantiza cinco segundos?** La ejecución con Hospital lento quedó dentro del plazo. La prueba de bloqueo SQLite lo superó. El proceso independiente elimina la espera por Hospital, mientras que el escalado aún requiere acceso de escritura.
- **¿Qué muestra el panel cuando aún no hay asignaciones?** Los cinco conteos y media nula. Cero segundos representa una observación real.
