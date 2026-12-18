# Evidencias · Equipo 12 · P08 Centro de Emergencias 112

**Corte del 16/12** · [Azure y validación Docker](#cierre-del-despliegue-en-azure) · [Diez hitos](#diez-hitos-del-profesor) · [Entrega](#entrega-y-requisitos-abiertos)

## Histórico

Verificación local del 11 de diciembre de 2026 en `e12/jorge-backend`. Las pruebas usaron Python 3.12, SQLite temporal, solicitudes en proceso, tokens RSA sintéticos y dependencias simuladas. El acceso saliente por socket se bloqueó durante las ejecuciones de pytest. Los hitos se registran como cambios de trabajo, con los resultados de esta verificación.

| Hito | Evidencia comprobada |
| --- | --- |
| Alta y consulta | `tests/test_e11_incidentes.py` comprueba creación persistente, tipos, límites, roles, acceso por propietario o inspector, `401`, `403`, `404`, idempotencia, `409` y concurrencia. |
| Alta transaccional | Un fallo en la escritura de idempotencia revierte al mismo tiempo el incidente y la entrada de cola. El reintento posterior crea el incidente. |
| Cola persistente | `tests/test_e11_cola.py` comprueba gravedad 5 antes de avisos leves, orden de antigüedad, reservas simultáneas sin duplicados, recuperación al vencer y rechazo de tokens de reserva obsoletos. La prueba de reinicio abre la misma SQLite desde procesos nuevos y verifica la demora y el número de intentos. |
| Auditoría e integridad | Las pruebas comprueban los cuatro estados, el acceso inspector y la clasificación de un incidente reservado, reprogramado y escalado como pendiente. |
| Confirmación y outbox | Con un evento sintético, la prueba persiste asignación y outbox juntos o revierte ambos si falla la escritura local. |
| Primitiva de escalado | Con Hospital simulado y reloj controlado, la prueba admite nuevas emergencias mientras el intento sigue en curso, marca el crítico dentro de la ventana simulada y conserva el reintento. Esto verifica la lógica local. El plazo en despliegue queda pendiente de medición. |
| Compatibilidad del cargador | Se ejecutó en memoria el `app/dominio.py` de `8ec60ce` y cargó `equipo.dominio` con las cinco exportaciones requeridas. El arnés de pruebas monta la API común con P08 antes de que el cargador llegue a `main`. |

## Reproducir

Desde la raíz, en un entorno con las dependencias de `requirements.txt` instaladas y configuración de pruebas local, ejecuta las suites que correspondan.

```bash
python3 -B -m pytest -q -p no:cacheprovider tests
python3 -B -m pytest -q -p no:cacheprovider tests/test_contrato.py
python3 -B -m pytest -q -p no:cacheprovider tests/test_e11_*.py
```

| Ejecución | Superadas | Fallidas |
| --- | ---: | ---: |
| Suite completa de `tests/` y P08 | 71 | 0 |
| Contrato común, incluido en la suite completa | 8 | 0 |
| P08, incluido en la suite completa | 37 | 0 |

Cada ejecución emitió un aviso de deprecación de Starlette por el uso de `httpx` en `TestClient`. La integración externa, la decisión sobre `202` y el significado operativo del escalado quedan pendientes en [INTERFACES.md](INTERFACES.md).

## Auditoría posterior

| Ejecución tras las correcciones | Superadas | Fallidas |
| --- | ---: | ---: |
| Rama local, suite completa | 78 | 0 |
| Rama local, P08 | 44 | 0 |
| Copia temporal de `origin/main` (`cc3e97f`) con P08, sin fusionar | 99 | 0 |

Las dos primeras ejecuciones usan los mismos comandos de la sección anterior. La nueva prueba de dos réplicas levanta dos procesos con la aplicación ASGI, firma RSA de prueba y una SQLite compartida. Los dos reciben el mismo ID, uno reproduce la respuesta y solo uno obtiene la reserva. Las pruebas nuevas verifican la documentación OpenAPI de incidentes, el desafío Bearer, errores sin reflejo de datos, el límite de cuerpo sin `Content-Length` y el `503` bajo contención real.

Los cargadores de `8ec60ce` y del nuevo `origin/main` reexportaron los cinco elementos. Una verificación de contención real confirmó que una escritura que se solapa con el vencimiento puede retrasar el escalado local más de cinco segundos. El incidente y su marca quedaron persistidos. Se reprodujo también que el `POST /v1/eventos` común admite una entrada sin la `fecha` exigida por el contrato. Ese ajuste corresponde al código común.

## Fase 2 · Contención de escritura en SQLite

El alta abre `BEGIN IMMEDIATE` para guardar el incidente, la entrada de cola creada por el trigger y la respuesta idempotente. El camino común también toma el bloqueo al consultar una clave repetida. Compiten por el mismo escritor las confirmaciones y sus callbacks de outbox, los reintentos, las actualizaciones del outbox común y el arranque que reaplica el esquema y el relleno de la cola. Antes de esta fase, reservar y vigilar tomaban ese bloqueo incluso en sondeos sin trabajo, con la espera de hasta 10 s de la conexión común.

Los dos sondeos del P08 consultan primero en lectura WAL. Solo abren `BEGIN IMMEDIATE` si encuentran trabajo y repiten la selección bajo el bloqueo para preservar prioridad, atomicidad y exclusión entre réplicas. La conexión del sondeo usa 50 ms de espera de SQLite por intento de bloqueo y permite distinguir contención de cola vacía. El vigilante usa el orden del índice de vencimientos, también cuando coinciden los plazos, y confirma cada lote antes de devolver sus identificadores. Se conservan las firmas públicas, el trigger, los tokens de reserva, el protocolo idempotente y la transacción común usada al confirmar o reprogramar.

Para el código común, queda propuesta una opción de tiempo de espera por operación conservando el valor predeterminado para sus consumidores, configurar WAL al inicializar la base y comprobar `c.in_transaction` antes de hacer rollback. Actualmente un `BEGIN IMMEDIATE` fallido puede quedar enmascarado por el intento de rollback. Los cambios de timeout permiten reaccionar antes al bloqueo. Cumplir un plazo estricto también requiere limitar el tiempo que un escritor retiene SQLite y medir la espera de admisión, la capacidad del vigilante y la recuperación tras reinicios.

### Medición reproducible

Dos procesos ASGI con SQLite compartida realizaron ráfagas de altas concurrentes, primero con avisos leves y después con críticos mientras había un escritor reteniendo el bloqueo. Los workers de prueba simularon timeout de Hospital y reprogramaron las reservas. Se reinició una réplica con una reserva sin confirmar; la réplica nueva recuperó el mismo incidente con un token nuevo en el segundo intento. En cada ejecución hubo 129 respuestas `201`, 128 incidentes pendientes únicos y 16 críticos. La petición duplicada entre réplicas conservó un único ID.

```bash
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --referencia 7610923 --retencion 0.65
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --retencion 0.65
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --retencion 2.45
python3 -B -m pytest -q -p no:cacheprovider tests
```

El vigilante de prueba sondeó cada 25 ms entre intentos. Un lector independiente observó cada marca tras el commit con un intervalo de 10 ms entre lecturas. El tiempo desde el envío incluye la espera para entrar en la transacción de alta. `EXPLAIN QUERY PLAN` confirmó que el orden nuevo conserva el índice `cola_incidentes_criticos` y elimina el `TEMP B-TREE` para empates de vencimiento. La suite final obtuvo **113 superadas y 0 fallidas**, incluidas **46 del P08**. Starlette emitió un aviso de deprecación de `TestClient`.

| Ejecución | Bloqueo de escritura (s) | Mayor sondeo del vigilante (s) | Sondeos ocupados del vigilante | Máximo visible desde alta (s) | Máximo visible desde envío (s) | En menos de 5 s desde alta / envío |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Referencia `7610923`, bloqueo corto | 0,6533 | 1,4939 | 0 | 3,6894 | 4,0851 | 16/16 · 16/16 |
| Fase 2, bloqueo corto | 0,6540 | 0,0621 | 12 | 3,5467 | 4,3115 | 16/16 · 16/16 |
| Fase 2, bloqueo largo | 2,4511 | 0,0617 | 54 | 5,3369 | 6,2402 | 5/16 · 1/16 |

Los sondeos ocupados de la fase 2 devolvieron la contención a la réplica, que pudo volver a intentarlo en el siguiente ciclo. Con bloqueo corto bajó el máximo de espera de un sondeo y el peor tiempo desde envío pasó de 4,0851 a 4,3115 s en estas ejecuciones. Con bloqueo largo, 11 críticos sobrepasaron 5 s desde el alta y 15 desde el envío. Los 16 quedaron persistidos y escalados localmente. La medición verifica el marcador SQLite y su visibilidad tras el commit. El escalado operativo y el criterio de aceptación requieren el acuerdo del profesor.

#### Tiempos individuales

Cada celda indica segundos hasta observar el escalado local, desde el alta persistida y desde el envío HTTP, respectivamente. Los nombres son claves sintéticas de la carga.

| Caso | Referencia, bloqueo corto | Fase 2, bloqueo corto | Fase 2, bloqueo largo |
| --- | --- | --- | --- |
| con-bloqueo-0-critico-00 | 3,010 / 3,682 | 3,021 / 3,796 | 3,022 / 6,158 |
| con-bloqueo-0-critico-01 | 3,005 / 3,882 | 3,008 / 3,682 | 3,026 / 5,754 |
| con-bloqueo-1-critico-00 | 3,006 / 4,085 | 3,016 / 4,311 | 3,003 / 6,240 |
| con-bloqueo-1-critico-01 | 3,029 / 4,007 | 3,010 / 3,889 | 3,030 / 5,963 |
| critico-idempotente | 3,651 / 3,660 | 3,524 / 3,530 | 5,318 / 5,324 |
| critico-reinicio | 3,010 / 3,025 | 3,023 / 3,035 | 3,034 / 3,045 |
| inicial-0-critico-00 | 3,689 / 3,705 | 3,547 / 3,554 | 5,235 / 5,241 |
| inicial-0-critico-01 | 3,678 / 3,694 | 3,545 / 3,550 | 5,226 / 5,236 |
| inicial-0-critico-02 | 3,668 / 3,682 | 3,536 / 3,544 | 5,224 / 5,232 |
| inicial-0-critico-03 | 3,662 / 3,676 | 3,529 / 3,539 | 5,222 / 5,229 |
| inicial-0-critico-04 | 3,658 / 3,667 | 3,526 / 3,537 | 5,216 / 5,223 |
| inicial-1-critico-00 | 3,608 / 3,615 | 3,531 / 3,536 | 5,337 / 5,347 |
| inicial-1-critico-01 | 3,603 / 3,611 | 3,522 / 3,529 | 5,333 / 5,344 |
| inicial-1-critico-02 | 3,597 / 3,606 | 3,520 / 3,526 | 5,329 / 5,338 |
| inicial-1-critico-03 | 3,591 / 3,602 | 3,514 / 3,520 | 5,323 / 5,334 |
| inicial-1-critico-04 | 3,586 / 3,596 | 3,512 / 3,516 | 5,320 / 5,330 |

## Fase 3 · Integración conjunta

La fusión local `2fe2eaa` incorpora `b128200` de Jorge y `916beff` de Miguel. El árbol conserva la cola de lecturas WAL, `BEGIN IMMEDIATE` y 50 ms de espera de bloqueo. Se incorporaron los diez archivos de Miguel que ya estaban en el P08 y sus tres suites se incorporaron a la rama conjunta. Las suites del P08 se ejecutan ahora desde `tests/test_e11_*.py`. El [registro de la integración inicial de Miguel](#integración-inicial-de-miguel) conserva las mediciones de su rama. Se incorporaron `08583a8`, que añade la renovación del token de servicio tras un `401`, y `2844ea2`, que añade el alta de pacientes de Hospital y retira la incorporación accidental de Pasarela de Pagos.

El worker ejecuta Hospital después de confirmar la reserva y usa una nueva transacción para el resultado. Una reserva obsoleta no ejecuta el callback de outbox. El vigilante vive en un proceso independiente, sondea cada 100 ms y vuelve a sondear sin pausa al completar un lote de 100. La contención transitoria queda registrada y la cola conserva sus intentos, reservas y marcas. La prueba de contención histórica de Miguel se adaptó al resultado real de la cola de 50 ms y mantiene la comprobación de incumplimiento y marca única. El panel calcula los conteos y la media a partir de SQLite.

### Medición con worker y vigilante integrados

El arnés ejecutó dos procesos ASGI con los bucles integrados, un reinicio de réplica con reserva sin confirmar, ráfagas leves y críticas, SQLite WAL compartida y dependencias simuladas. El reinicio recuperó la misma reserva en intento 2 con otro token. Cada escenario obtuvo 129 respuestas `201` para 128 incidentes únicos, con una repetición idempotente y 16 críticos marcados localmente. La persistencia y el escalado se cronometran al hacerse visibles para un lector independiente, con un intervalo de observación de 10 ms entre lecturas.

```bash
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --escenario hospital-lento --retencion 0.65
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --escenario hospital-caido --retencion 2.45
python3 -B app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py --escenario notificaciones-caidas --retencion 0.65
```

| Escenario | Bloqueo real (s) | Peor sondeo (s) | Máximo desde persistencia (s) | Máximo desde envío (s) | Críticos ≥ 5 s desde persistencia / envío |
| --- | ---: | ---: | ---: | ---: | --- |
| Hospital lento, 22 consultas de 600 ms simuladas | 0,654 | 0,062 | 3,537 | 4,318 | 0/16 · 0/16 |
| Hospital caído, 382 consultas fallidas simuladas | 2,454 | 0,064 | 5,345 | 6,461 | 11/16 · 15/16 |
| Notificaciones caídas, 272 envíos fallidos simulados | 0,655 | 0,059 | 3,543 | 4,434 | 0/16 · 0/16 |

Los dos escenarios de Hospital finalizaron con `128 = 0 + 128 + 0`. En el de Notificaciones, las confirmaciones sintéticas de los leves produjeron `128 = 112 + 16 + 0` y 112 filas de outbox distintas, todas pendientes. Quedaron cero incidentes perdidos y cero altas, asignaciones o filas de outbox duplicadas. Los reenvíos de red pueden repetir el mismo ID. La prueba con caída y pérdida de acuse observa un efecto en el receptor simulado, que deduplica ese ID. El comportamiento del consumidor real de P02 aún debe acordarse.

El sondeo acotado mantiene disponible el bucle de vigilancia durante la contención. Un escritor prolongado sigue impidiendo escribir, y el alta común puede esperar antes de persistir. Las métricas desde el envío incluyen esa espera. Los lotes limitan lo que escribe cada transacción y la anticipación probada deja margen frente a bloqueos breves. SQLite comparte el escritor entre la cola, las altas y el outbox. No dispone de una prioridad de escritura por gravedad. Queda por acordar el criterio operativo con el profesor antes de variar ese margen, y medirlo con el despliegue y el flujo de atención reales. La propuesta de parametrizar el timeout y proteger el rollback de `app/comun/db.py` se mantiene en Fase 2.

#### Tiempos individuales de Fase 3

Cada celda indica segundos observados desde persistencia y desde envío, respectivamente.

| Caso | Hospital lento | Hospital caído | Notificaciones caídas |
| --- | --- | --- | --- |
| con-bloqueo-0-critico-00 | 3,008 / 3,997 | 3,094 / 6,461 | 3,020 / 4,434 |
| con-bloqueo-0-critico-01 | 3,107 / 3,892 | 3,076 / 6,029 | 3,013 / 3,908 |
| con-bloqueo-1-critico-00 | 3,020 / 4,318 | 3,089 / 6,353 | 3,010 / 4,322 |
| con-bloqueo-1-critico-01 | 3,007 / 4,210 | 3,078 / 6,247 | 3,026 / 4,022 |
| critico-idempotente | 3,502 / 3,522 | 5,334 / 5,343 | 3,520 / 3,536 |
| critico-reinicio | 3,029 / 3,057 | 3,049 / 3,076 | 3,095 / 3,111 |
| inicial-0-critico-00 | 3,491 / 3,547 | 5,232 / 5,246 | 3,499 / 3,510 |
| inicial-0-critico-01 | 3,537 / 3,545 | 5,221 / 5,241 | 3,373 / 3,503 |
| inicial-0-critico-02 | 3,525 / 3,537 | 5,221 / 5,236 | 3,456 / 3,466 |
| inicial-0-critico-03 | 3,525 / 3,532 | 5,221 / 5,233 | 3,444 / 3,459 |
| inicial-0-critico-04 | 3,514 / 3,525 | 5,210 / 5,228 | 3,444 / 3,455 |
| inicial-1-critico-00 | 3,480 / 3,527 | 5,345 / 5,369 | 3,543 / 3,557 |
| inicial-1-critico-01 | 3,502 / 3,525 | 5,345 / 5,361 | 3,543 / 3,554 |
| inicial-1-critico-02 | 3,502 / 3,519 | 5,301 / 5,357 | 3,533 / 3,551 |
| inicial-1-critico-03 | 3,502 / 3,509 | 5,334 / 5,353 | 3,533 / 3,543 |
| inicial-1-critico-04 | 3,491 / 3,505 | 5,334 / 5,348 | 3,520 / 3,540 |

### Docker local

Docker Desktop `29.9.3` y Compose `v5.7.0`. Se arrancó el proyecto aislado `p08-fase3-local` con Identidad falsa, dos réplicas API saludables, nginx en puerto 80, worker y vigilante. Salud, información, métricas, consulta, panel y auditoría devolvieron `200` por nginx. El alta devolvió `201` y la repetición devolvió el mismo ID. Con una réplica parada, la otra sostuvo una consulta `200` y un alta `201`. Después del arranque ambas réplicas leyeron los dos incidentes y la misma marca anterior. Un `SIGTERM` dentro del worker y el vigilante provocó un reinicio automático de cada uno y conservó los datos. El crítico de Docker dejó una marca local a `3,0763 s` desde el alta almacenada. Los ensayos de carga de la tabla anterior corresponden a procesos ASGI locales con dependencias simuladas.

Se reconstruyó la imagen desde el árbol versionado de `d613226`, con `08583a8` integrado. Al aplicar Compose se verificó la configuración privada en las dos API, el worker y el vigilante sin mostrar la credencial. Compose rechazó la configuración de prueba sin `SERVICIO_CLAVE`. Tras recrear las API, nginx respondió `200`, la auditoría devolvió `2 = 0 + 2 + 0` y el panel mostró dos pendientes. El ensayo usa Identidad falsa.

### Suite de cierre

| Suite y revisión de main | Superadas | Fallidas | Omitidas |
| --- | ---: | ---: | ---: |
| Completa sobre `08583a8` | 159 | 0 | 21 |
| Completa sobre `2844ea2` | 166 | 0 | 0 |
| P08 sobre `2844ea2` | 87 | 0 | 0 |

La suite completa se ejecutó con `python3 -B -m pytest -q -rs` y la específica con `python3 -B -m pytest -q tests/test_e11_*.py`. Las tres suites reubicadas están incluidas en ambos recuentos. Las 21 omisiones del primer árbol eran `TODO` de Pasarela de Pagos. La reversión las retiró de la suite posterior. Starlette emitió un aviso por el uso de `httpx` en `TestClient`.

### Organización de pruebas de la PR #27

La colección final con `python3 -B -m pytest --collect-only -q` encontró 171 pruebas sin errores. `python3 -B -m pytest -q tests/test_e11_*.py` superó las 87 del P08 y `python3 -B -m pytest -q` superó las 171 del repositorio. Se conservaron las aserciones. Las fixtures se importan solo en las suites E11 y aíslan el hilo común de outbox mientras esas pruebas se ejecutan. El script independiente de medición sigue en `pruebas/medir_escalado.py` del P08.

### Revisión del arranque y reinicio de procesos en la PR #27

Las dos pruebas usan `multiprocessing.get_context("spawn")`. Las réplicas confirman que FastAPI ha arrancado antes de lanzar las altas juntas. La reserva reintenta solo si SQLite indica contención transitoria, con un límite de 5 s. El vigilante anuncia que el esquema está preparado y sale mediante su evento de parada. Se comprueban los códigos de salida, la misma fila para dos altas idempotentes, una única reserva y la persistencia de las marcas entre procesos.

Para repetir los casos desde la raíz en macOS, con las dependencias de `requirements.txt`:

```sh
for intento in 1 2 3 4 5 6 7 8 9 10; do
  python3 -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning \
    tests/test_e11_incidentes.py::test_idempotencia_y_reserva_en_dos_replicas \
    tests/test_e11_integracion_miguel.py::test_vigilante_reinicia_proceso_y_conserva_escalados || break
done
```

En macOS con Python 3.12.10 se superaron las diez repeticiones de cada caso (20 ejecuciones, 0 fallos, 0 omisiones). La suite P08 obtuvo 87 aprobadas y la completa 171, sin fallos ni omisiones. Al ejecutar primero E11 y después las pruebas de los demás equipos, se obtuvieron también 171 aprobadas. La verificación de ambos órdenes trató cualquier excepción no manejada en hilos como error. La advertencia conocida de Starlette sobre `TestClient` sigue presente. Queda pendiente ejecutar en Windows.

Las restricciones de contrato que guían estas pruebas proceden del OpenAPI del P08. El alta exige JWT RS256 de Identidad, rol `ciudadano` o `servicio`, `Idempotency-Key` de hasta 100 caracteres, `ubicacion` y `descripcion` de 1 a 200 caracteres y `gravedad` entera de 1 a 5. Se rechazan propiedades extra. Se persiste la respuesta `201` junto con el incidente; la misma clave con otro cuerpo devuelve `409`. La consulta admite al creador o inspector y devuelve uno de los estados `recibido`, `asignado`, `en_camino` o `cerrado`. El panel es exclusivo del inspector.

### Diez hitos del profesor

| Hito | Commit y prueba | Evidencia disponible y pendiente |
|---|---|---|
| H1 · Plazos, reintentos e idempotencia | `4c33b21`, `replay_y_conflicto_con_escritor_activo` | Conservación de la respuesta en replay y reintentos locales. Pendientes el plazo de cinco segundos, el escalado operativo y la admisión idempotente con P06. |
| H2 · API y OpenAPI | `be0c71a`, `916beff`, `openapi_publica_seguridad_y_codigos_del_contrato` | Rutas y autorización verificadas, incluido el panel de inspector. Pendientes el resultado oficial de conformidad, el 201/202 y la validación común de la fecha de eventos. |
| H3 · Concurrencia | `5f14612`, `4bc7a73`, `reservas_simultaneas_son_exclusivas` | Dos procesos, reservas atómicas, vencimiento, confirmación obsoleta, un ID por alta idempotente y 60/60 arranques concurrentes. |
| H4 · Eventos y outbox | `4c33b21`, `outbox_recupera_identificador_y_destino_descarta_repetidos` | Confirmación y outbox en el mismo commit. El simulador conserva un efecto tras perder el acuse. Falta la comprobación en el buzón real de P02. |
| H5 · Persistencia, copias o CAP | `34ad1c5`, `pruebas/ensayar_restauracion.py` | WAL y volumen conservados. Restauración aislada con tres incidentes y copia íntegra verificada en Azure. Pendiente acreditar recuperación ante pérdida de la VM. |
| H6 · Réplicas, límites y modo degradado | `7fb02eb`, `043f00c`, `pruebas/ensayar_replicas.sh` y `pruebas/ensayar_429_nginx.py` | Dos series locales de 10/10 y ensayo de 341 rechazos 429 con 16/16 sondas HTTP 200. Configuración efectiva verificada en Azure. Faltan la carga de ciudad y la cuota agregada por sujeto. |
| H7 · Docker, salud y reinicio | `7fce239`, `pruebas/ensayar_replicas.sh` | Recuperación y reinicio completo en local. Cinco contenedores y dos API saludables verificados en Azure. |
| H8 · Analítica | `916beff`, `ciclo_real_panel_outbox_y_auditoria` | Panel de inspector con abiertos por gravedad, críticos pendientes y media de asignación persistida. |
| H9 · Métricas, registros y alertas | `7fce239`, `429_y_registro_json_comunes` y registro `critico_escalado` | Métricas RED y marca crítica comprobadas. Faltan el canal y el acuse de escalado, y las capturas del panel durante la ronda. |
| H10 · CI y prueba de caos propia | `8dfc51b`, `pruebas/ensayar_replicas.sh` y [CI de la PR #110](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/110/checks) | Suite, build y caos local con caídas, escritor retenido y reinicios. Pendiente la observación con las dependencias de la ciudad. |

El enunciado pide adjuntar capturas auténticas a las pruebas de cada hito. El [cierre PE3](CIERRE_PE3.md) enlaza registros primarios saneados de los diez hitos y distingue las capturas de pantalla y los informes oficiales pendientes.

El ensayo y el despliegue remoto requieren autorización. [DESPLIEGUE.md](DESPLIEGUE.md) contiene el procedimiento y las variables privadas. La emisión de tokens de servicio quedó confirmada por Jorge en una [comprobación posterior](EVIDENCIAS.md#confirmación-posterior-de-jorge-y-verificación-de-la-entrega). P02 debe confirmar la interpretación del evento y la resolución del destinatario. P06 debe confirmar el formato de camas, la autorización profesional de ingresos y la referencia de paciente. El profesor debe definir el escalado operativo y resolver el `201` del OpenAPI frente al `202` de la ficha.

### Integración inicial de Miguel

Registro histórico de `p08/integraciones-miguel`. El commit `224cbf6` conservó los siete archivos iniciales. `e8fdd39` incorporó `origin/main` en `3a7b278` y `0ed391d` incorporó `origin/e12/jorge-backend` en `7610923`, que contenía `be0c71a`. Las dos fusiones fueron limpias. En Python 3.12.16, con SQLite temporal, datos sintéticos y dependencias simuladas, se registraron 143 pruebas aprobadas antes de la integración funcional, 84 propias al terminar (44 de Jorge, 32 previas de Miguel y 8 nuevas) y 151 aprobadas en la suite final, con cero fallos finales. El aviso de Starlette sobre TestClient ya aparecía. La copia revisada en esa fase carecía del script oficial de conformidad y de Docker operativo. La validación Docker posterior de la rama conjunta consta arriba.

| Comprobación | Resultado original |
| --- | --- |
| HTTP y concurrencia | Se probó la propagación del ID en llamadas con contexto, el plazo parametrizado y los reintentos comunes de operaciones idempotentes. Se verificaron FIFO, una única confirmación entre workers concurrentes, vencimiento de reserva y rechazo de una confirmación obsoleta. También se comprobó el `429` por instancia. |
| Outbox | Con P02 simulado hubo tres envíos con el mismo ID tras una caída y la pérdida del acuse, con un único efecto en el receptor. Un fallo al persistir el evento revirtió la asignación. Dos emisores comunes pueden enviar la misma fila. El receptor debe deduplicar por ID en la transacción del efecto. Una reserva con caducidad en el outbox común requeriría coordinación con su mantenedor. |
| Hospital lento | Con cuatro altas HTTP sintéticas y dos vigilantes, las marcas locales se observaron a **3,070, 3,059, 3,048 y 3,038 s** desde antes del POST. Los incidentes seguían en `recibido`, con una sola marca cada uno. El reinicio real del vigilante preservó la marca anterior y escaló el siguiente crítico. |
| Contención SQLite | Con una antigüedad preparatoria de 4,9 s y un escritor retenido 250 ms, el escalado local se observó a **5,256 s** de edad. El timeout común de SQLite permite esperar hasta 10 s. El sondeo corto del P08 se incorporó después. |
| Panel y observabilidad | ASGI real con SQLite, acceso inspector, declaración Bearer en OpenAPI y consistencia con auditoría y asignación sintética. Los niveles sin incidentes aparecen con cero; la media es `null` cuando faltan observaciones. Se verificaron métricas RED, 5xx, peticiones en curso, p50/p99, registros JSON, resultados del worker y marcas críticas. El límite de 20 rps y las métricas RED operan por proceso y nginx aplica su propio límite por IP. |

Para reproducir los dos escenarios de plazo desde la raíz, ejecuta `python3 -m pytest -s tests/test_e11_integracion_miguel.py::test_vigilante_real_bajo_hospital_lento_y_concurrencia tests/test_e11_integracion_miguel.py::test_contencion_sqlite_impide_escalar_a_tiempo`. La segunda prueba mantiene una antigüedad preparatoria sintética. Las medidas integradas de la Fase 3 usan el reloj real desde los hitos registrados en su sección.

En la primera integración el worker reservaba durante 6 s, consultaba Hospital fuera de la transacción con un intento y un plazo HTTP de 2 s, y reprogramaba con demoras de 1, 2, 4, 8, 16, 32 y hasta 60 s. El plazo HTTP se aplica por fase. Pueden sumarse la llamada a Identidad y la espera por el bloqueo del token. Los 6 s fijan cuándo se puede recuperar la reserva. El vigilante independiente usa una anticipación de 2 s, una cadencia de 100 ms y lotes de 100. La confirmación válida con referencia de Hospital y el evento usan la misma conexión. Una confirmación obsoleta descarta ambos cambios.

P06 dejaba abierto el esquema del mapa de camas por planta. El adaptador valida provisionalmente cantidades no negativas. La disponibilidad deja pendiente el incidente y la admisión requiere confirmar permiso profesional, identidad del paciente y clave estable por incidente incluso si se pierde el acuse. El mínimo inicial con P02 era `incidente_id` y `gravedad`. El callback de la rama conjunta incluye `llamante` y `prioridad` con la propuesta descrita en [INTERFACES.md](INTERFACES.md). Quedan por confirmar el destinatario, la resolución de su identidad y quién avisa si P06 consume el evento. En esta fase seguían por confirmar la URL y la rotación de P01. La prueba usó Identidad simulada, RS256 y JWKS con credenciales sintéticas. La API puede verificar un token válido de clave conocida durante una caída de P01; la emisión de otro token depende de P01.

[DESPLIEGUE.md](DESPLIEGUE.md) conserva la configuración vigente para ejecutar `web:app`, worker, vigilante y Compose con las tres entradas en la misma SQLite. El procedimiento privado de ciudad debe estar disponible en las réplicas y en ambos procesos de fondo. El cargador y el ciclo de vida comunes arrancan el outbox desde las réplicas web.

## Fase 5 · Estabilización final

Verificación local del 13 de diciembre de 2026 sobre `308fa18`, con el entorno existente `.venv` y Python 3.12.10 en macOS. El fast-forward incorporó cambios de E10 y la URL de Notificaciones en `ciudad.json`. La rama publicada de Miguel seguía en `916beff`, ya integrado en la PR #27. La rama remota `fix/eventos-origen` propone verificar el origen del evento contra el sujeto del token. Ese cambio quedaba fuera del `main` verificado.

### Aislamiento del outbox

`tests/conftest.py::cli` abre el `TestClient` del servicio común durante la sesión. El lifespan de `app/main.py` arranca un emisor daemon y carece de parada y `join`. Las pruebas del ejemplo pueden dejar notificaciones en su propia base cuando se configura su URL. El hilo puede estar dentro de `_enviar_pendientes` cuando E11 cambia globales de prueba para su propia base y transporte. El antiguo reemplazo por una función vacía afectaba llamadas futuras; un sondeo ya entrado podía alcanzar el `pytest.fail` de la barrera de red o cruzar bases entre lectura y actualización.

Se reprodujo de forma controlada con el hilo real y un evento sintético, deteniéndolo después del SELECT y antes del envío. Al instalar los mocks con el patrón anterior, el hilo falló al alcanzar `prohibida`. Con la coordinación nueva, terminó el envío simulado y marcó la fila antes de entrar al ámbito E11. El plugin local instala un cerrojo reentrante alrededor del sondeo durante la colección. La fixture E11 lo adquiere antes de reemplazar dependencias y lo conserva hasta restaurarlas. El hilo común sigue funcionando fuera de ese ámbito. Las pruebas conservan la protección de red y ejecutan el emisor real, la transacción, la idempotencia y las entregas simuladas. El arreglo de producción compartido que se propone discutir es devolver una señal de parada y el hilo desde `arrancar_envio`, usar una espera interrumpible y detenerlo con `join` en la salida del lifespan.

| Verificación con excepciones de hilos como errores | Superadas | Fallidas | Omitidas |
| --- | ---: | ---: | ---: |
| Colección completa | 210 casos recogidos | 0 errores de colección | 0 |
| P08 | 91 (87 anteriores y 4 casos nuevos) | 0 | 0 |
| Suite completa, orden normal | 210 | 0 | 0 |
| Suite completa, E11 primero | 210 | 0 | 0 |
| Suite completa, E11 al final | 210 | 0 | 0 |
| Cinco repeticiones de cuatro casos sensibles | 20 | 0 | 0 |

La única advertencia por ejecución fue la deprecación de Starlette sobre `TestClient` y HTTPX. No hubo excepciones no manejadas en hilos. Comandos desde la raíz con un entorno de prueba sin URLs reales:

```sh
export CIUDAD_JSON= IDENTIDAD_URL=http://identidad.invalid
.venv/bin/python -B -m pytest --collect-only -q
.venv/bin/python -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning tests/test_e11_*.py
.venv/bin/python -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
```

Para repetir los órdenes, pasad a pytest primero los archivos `tests/test_e11_*.py` y después los demás `tests/test_*.py`, o invertid los dos grupos sin incluir un archivo dos veces. Los cuatro casos de cada repetición cubrieron dos réplicas con idempotencia, reinicio del vigilante, el ciclo completo de outbox y el umbral tras reprogramar.

### Escalado local con SQLite

El alta, reservas, reprogramación, confirmación y escritura del outbox compiten por un solo escritor. WAL permite lecturas simultáneas. Mientras `BEGIN IMMEDIATE` esté retenido, ningún proceso puede persistir una nueva alta ni una marca elegible. El timeout de sondeo de 50 ms limita cada intento del vigilante, pero no la retención del escritor. El alta idempotente espera en la transacción común antes de calcular `creado`. Esa espera explica parte del desfase entre las dos medidas y puede agotar el presupuesto desde HTTP por sí sola. El worker llama a Hospital fuera de las transacciones. Si pierde la reserva durante una espera o reinicio, otro intento puede recuperarla con otro token.

El vigilante puede marcar desde los 2 s de edad cuando el crítico sigue pendiente tras un intento reprogramado. La reprogramación se reconoce por `disponible_en > creado`. Los incidentes sin reprogramar conservan el umbral de 3 s. El margen se aplica solo al registro local y permite actuar antes cuando ya hubo un intento sin asignación. Se mantienen los sondeos de 100 ms, el lote de 100, WAL y la revalidación dentro de la transacción. `EXPLAIN QUERY PLAN` conserva el índice parcial por vencimiento para el vigilante y el índice parcial de prioridad para las reservas. La marca es efectiva al confirmar la escritura. Conserva el estado `recibido`, su plazo original y los reintentos. Un fallo sigue siendo posible si otro escritor impide el alta o el escalado durante demasiado tiempo. No se puede acreditar el escalado operativo hasta acordar quién actúa ante la marca y qué acuse lo confirma.

Medición con reloj real y el script sin cambios, primero en `308fa18` y después con la Fase 5. Se conservó la carga, los fallos simulados y la retención solicitada:

```sh
p=app/src/11-Centro-de-emergencias-112/pruebas/medir_escalado.py
.venv/bin/python -B "$p" --escenario hospital-lento --retencion 0.65
.venv/bin/python -B "$p" --escenario hospital-caido --retencion 2.45
.venv/bin/python -B "$p" --escenario notificaciones-caidas --retencion 0.65
```

Cada ejecución produjo 129 altas HTTP `201`, 128 IDs únicos, 128 filas de cola y de idempotencia, una repetición con el mismo ID y 16 críticos escalados. El reinicio recuperó la misma reserva en intento 2 con otro token. Se comprobó `recibidos = asignados + pendientes + cerrados`, sin incidentes perdidos ni filas duplicadas. En el escenario de Notificaciones hubo 112 asignaciones simuladas y 112 eventos de outbox distintos, todos pendientes por la caída simulada. En los otros dos escenarios los 128 incidentes siguieron pendientes, con cero asignaciones. Los casos de pytest comprueban además la reversión de la asignación al fallar el outbox y la deduplicación del efecto al reintentar un envío de acuse perdido.

| Escenario y ejecución | Retención real (s) | Peor sondeo (s) | Máximo persistencia / HTTP (s) | Por debajo de 5 s desde persistencia / HTTP |
| --- | ---: | ---: | ---: | ---: |
| Hospital lento, base | 0,6532 | 0,0642 | 3,5850 / 4,3644 | 16/16 / 16/16 |
| Hospital lento, primera con mejora | 0,6546 | 0,0576 | 3,5199 / 4,2233 | 16/16 / 16/16 |
| Hospital lento, final | 0,6537 | 0,0605 | 3,4721 / 4,4631 | 16/16 / 16/16 |
| Hospital caído, base | 2,4554 | 0,1209 | 5,4212 / 6,0715 | 5/16 / 1/16 |
| Hospital caído, primera con mejora | 2,4542 | 0,0025 | 2,0937 / 5,1571 | 16/16 / 15/16 |
| Hospital caído, final | 2,4551 | 0,0032 | 2,0560 / 5,1032 | 16/16 / 15/16 |
| Notificaciones caídas, base | 0,6520 | 0,0609 | 3,5937 / 4,6013 | 16/16 / 16/16 |
| Notificaciones caídas, primera con mejora | 0,6505 | 0,0049 | 2,0618 / 3,4430 | 16/16 / 16/16 |
| Notificaciones caídas, final | 0,6542 | 0,0041 | 2,0623 / 3,2121 | 16/16 / 16/16 |

En las dos ejecuciones con la mejora y Hospital caído, 16/16 cumplieron desde persistencia y 15/16 desde HTTP. Quedó un crítico fuera desde HTTP en cada una, a 5,1571 s en la primera y 5,1032 s en la final. Hospital lento cabe en el plazo en todas las ejecuciones, aunque el máximo HTTP final subió respecto de la base. Los tiempos incluyen la observación de persistencia y marca desde otro lector de SQLite, a intervalos de 10 ms.

#### Tiempos individuales de base y ejecución final

Cada celda contiene `segundos desde persistencia / desde HTTP`.

| Incidente | Hospital lento base | Hospital lento final | Hospital caído base | Hospital caído final | Notificaciones caídas base | Notificaciones caídas final |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `con-bloqueo-0-critico-00` | 3,0121 / 3,7082 | 3,0369 / 4,0399 | 3,0467 / 5,5548 | 2,0128 / 4,8920 | 3,0647 / 4,6013 | 2,0161 / 3,0131 |
| `con-bloqueo-0-critico-01` | 3,0100 / 4,0252 | 3,0366 / 4,1428 | 3,0447 / 5,9638 | 2,0086 / 4,4789 | 3,0502 / 4,0640 | 2,0018 / 3,2121 |
| `con-bloqueo-1-critico-00` | 3,0008 / 3,8109 | 3,0366 / 4,4631 | 3,0435 / 6,0715 | 2,0148 / 4,6926 | 3,0573 / 4,3833 | 2,0086 / 2,6938 |
| `con-bloqueo-1-critico-01` | 3,0325 / 4,3644 | 3,0367 / 3,9326 | 3,0467 / 5,5535 | 2,0140 / 5,1032 | 3,0669 / 4,4935 | 2,0053 / 2,9016 |
| `critico-idempotente` | 3,5351 / 3,5545 | 2,5154 / 2,5319 | 5,3532 / 5,3754 | 2,0315 / 2,0558 | 3,5358 / 3,5641 | 2,0343 / 2,0507 |
| `critico-reinicio` | 3,0174 / 3,0488 | 2,0065 / 2,0363 | 3,0183 / 3,0416 | 1,9976 / 2,0213 | 3,0420 / 3,0730 | 2,0436 / 2,0757 |
| `inicial-0-critico-00` | 3,5850 / 3,6059 | 3,4592 / 3,4854 | 5,2560 / 5,2830 | 2,0203 / 2,0323 | 3,5485 / 3,6460 | 2,0409 / 2,0698 |
| `inicial-0-critico-01` | 3,5725 / 3,5956 | 3,4462 / 3,4742 | 5,2560 / 5,2787 | 2,0070 / 2,0863 | 3,5937 / 3,6249 | 2,0307 / 2,0554 |
| `inicial-0-critico-02` | 3,5596 / 3,5887 | 3,4250 / 3,4694 | 5,2441 / 5,2673 | 2,0077 / 2,0217 | 3,5240 / 3,6223 | 2,0201 / 2,0449 |
| `inicial-0-critico-03` | 3,5466 / 3,5803 | 3,4250 / 3,4597 | 5,2315 / 5,2539 | 1,9973 / 2,0138 | 3,5698 / 3,5971 | 2,0305 / 2,2527 |
| `inicial-0-critico-04` | 3,5351 / 3,5714 | 3,4133 / 3,4493 | 5,2194 / 5,2495 | 2,0560 / 2,0689 | 3,5593 / 3,5807 | 2,0239 / 2,0637 |
| `inicial-1-critico-00` | 3,4207 / 3,4447 | 2,0053 / 2,0353 | 5,4212 / 5,4466 | 1,9973 / 2,0154 | 3,4513 / 3,4878 | 2,0134 / 2,0336 |
| `inicial-1-critico-01` | 3,4100 / 3,4399 | 2,0053 / 2,0285 | 5,4000 / 5,4279 | 2,0439 / 2,0702 | 3,4388 / 3,4703 | 2,0623 / 2,0908 |
| `inicial-1-critico-02` | 3,4100 / 3,4308 | 2,0171 / 2,0409 | 5,3881 / 5,4153 | 2,0439 / 2,0627 | 3,4283 / 3,4587 | 2,0623 / 2,0803 |
| `inicial-1-critico-03` | 3,3847 / 3,4170 | 3,4721 / 3,5638 | 5,3768 / 5,4008 | 2,0315 / 2,0526 | 3,4047 / 3,4459 | 2,0160 / 2,1006 |
| `inicial-1-critico-04` | 3,3847 / 3,4061 | 2,0044 / 2,0243 | 5,3642 / 5,3883 | 2,0188 / 2,0438 | 3,3928 / 3,4364 | 2,0398 / 2,0550 |

### Docker de Fase 5

Docker Desktop 29.9.3 y Compose v5.7.0. Se construyó una imagen desde una copia de `308fa18` con los tres módulos P08 modificados. El proyecto aislado `p08-fase5-local` arrancó dos réplicas API saludables, nginx, Identidad falsa, worker y vigilante. Se usaron puertos de loopback y SQLite compartida. Pasaron las sondas, información, métricas, alta con repetición idempotente, consulta, panel y auditoría. Con Hospital sin configurar, el worker realizó dos intentos y el vigilante registró una marca local a **2,0574 s desde `creado`**. El incidente y la marca se conservaron al reiniciar worker y vigilante; la auditoría dio `1 = 0 + 1 + 0`. Se detuvo el proyecto de ensayo conservando su volumen. La verificación en el servidor sigue pendiente. Los comandos de despliegue y comprobación están en [DESPLIEGUE.md](DESPLIEGUE.md).

## Fase 6 · Demostraciones del profesor

Base `308fa18`, estabilización local guardada en `4a612ae` y entorno existente `.venv` con Python 3.12.10. Los comandos exactos están en [DEMO_PRO.md](DEMO_PRO.md). Ambos escenarios usaron ASGI en proceso, SQLite temporal y dependencias simuladas.

- **Prioridad.** Dos ejecuciones dieron el mismo orden, crítico primero y leve más antiguo segundo. La asignación simulada fue visible a 0,0116 y 0,0132 s desde el POST, y a 0,0077 y 0,0081 s desde el timestamp de alta. Cada ejecución conservó 501 incidentes y filas de cola, con auditoría `501 = 1 + 500 + 0` y un evento transaccional de asignación. La prueba nueva verifica el orden completo de los 500 avisos leves tras el crítico.
- **Hospital.** El POST y su repetición devolvieron 201 y el mismo ID. El GET mantuvo `recibido`. Los intentos se observaron a 0,036, 1,061, 3,104 y 7,194 s desde el POST. Los tres primeros simularon timeout y el cuarto devolvió camas libres. La marca local se registró a 2,1085 s desde el POST y a 2,0944 s desde el timestamp de alta. Auditoría final `1 = 0 + 1 + 0`, una fila de cola e idempotencia, sin duplicados ni un evento de asignación.
- **HTTP 202.** El endpoint vigente mantiene 201. El experimento aislado con la función común y `codigo_ok=202` verificó commit visible desde otra conexión y replay del código original. La prueba nueva de 429 confirma que el límite deja intacta la clave de la petición rechazada y permite aceptar el mismo cuerpo y clave al recuperarse el cupo. Siguen activas las pruebas de 413 y de fallo de persistencia.
- **Plazo.** Se conservó la política de Fase 5. El último incumplimiento bajo bloqueo largo acumuló 3,0892 s desde HTTP hasta observar el alta y 2,0140 s desde ahí hasta observar la marca local. Anticipar la marca no puede eliminar la espera anterior a la persistencia. El ensayo anterior conserva 16/16 bajo cinco segundos desde persistencia y 15/16 desde HTTP.
- **Reinicio del vigilante.** La primera suite completa de esta fase dio 211 aprobadas y un fallo en la espera de disponibilidad del proceso. La prueba usa ahora un mensaje por pipe, con el mismo límite de arranque y las mismas aserciones de salida limpia y persistencia. Se mantuvo la parada cooperativa.

| Verificación final con excepciones de hilos como errores | Superadas | Fallidas | Omitidas |
| --- | ---: | ---: | ---: |
| Colección completa | 212 casos recogidos | 0 errores | 0 |
| P08 | 93 | 0 | 0 |
| Suite completa en orden normal | 212 | 0 | 0 |
| Suite completa con E11 al final | 212 | 0 | 0 |
| Diez repeticiones del reinicio con `spawn` en macOS | 10 | 0 | 0 |

La única advertencia de las ejecuciones finales fue la deprecación de Starlette sobre `TestClient` y HTTPX. No se verificó en Windows en esta fase. `ciudad.json` conservó el marcador de P08. La carga en ciudad corresponde al profesor. Siguen pendientes el alcance de HTTP 202 y la definición de escalado operativo. La propuesta de esta fase fue sustituida por el [acuerdo actualizado con Hospital](INTERFACES.md#acuerdo-actualizado-con-p06-hospital).

### Revisión de la PR #63 · Aislamiento del sondeo E11

Se retiró el plugin de sesión. CONTRIBUTING.md reserva `tests/` para los archivos con prefijo de equipo, así que el auxiliar `e11_sondeo.py` quedó en `pruebas/` del P08. La fixture importada por los módulos E11 instala la barrera durante cada módulo propio. Antes de aplicar mocks, espera a que cada hilo común de outbox llegue a su siguiente sondeo, tras terminar cualquier envío que hubiera iniciado. Las llamadas directas de las pruebas siguen ejecutando el emisor real, con transporte simulado. Al salir del módulo se restaura la función original y se liberan los emisores, después de restaurar los mocks de cada prueba.

Una comprobación local con dos emisores controlados mantuvo sus sondeos anteriores en curso al instalar la barrera. La fixture esperó a los dos antes de ceder el control. Se comprobó que la llamada directa E11 podía ejecutar el sondeo durante ese período y que ambos emisores reanudaban la función original al salir de la fixture.

| Ejecución con excepciones de hilos como errores | Superadas | Fallidas | Omitidas |
| --- | ---: | ---: | ---: |
| Suite completa en orden normal | 310 | 0 | 0 |
| Suite completa con E11 primero | 310 | 0 | 0 |
| Suite completa con E11 al final | 310 | 0 | 0 |
| P08 | 93 | 0 | 0 |

La única advertencia fue la deprecación de Starlette sobre `TestClient` y HTTPX. No se repitieron las mediciones de SQLite. Sigue vigente el límite observado de 5,1032 s desde HTTP con Hospital caído y bloqueo largo.

## Integraciones finales de Miguel · verificación local

Las mediciones de esta sección se hicieron sobre `169a4e9ee5c8` con los cambios locales de Miguel. La PR #27 confirma el criterio de colocar las pruebas en `tests/test_e11_*.py` y recoge el estado de la coordinación con P01, P02 y P06 en aquella revisión. [PR #27](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/27)

| Verificación | Resultado |
| --- | --- |
| Integración dirigida P08 y disponibilidad P06 | 46 pruebas superadas antes de extender la prueba del punto de entrada web. |
| Pruebas propias `tests/test_e11_*.py` | 100 superadas con la comprobación de arranque web. |
| Suite general | 317 superadas. Una advertencia de deprecación de Starlette TestClient en ambos recorridos. |
| Prioridad con 500 leves | El crítico obtuvo la primera reserva y el leve más antiguo la segunda. Confirmación simulada visible a 0,0123 s desde POST y 0,0079 s desde alta. Auditoría `501 = 1 + 500 + 0`. |
| Caída y recuperación de Hospital | POST y replay 201 con el mismo ID. El GET siguió en `recibido`. Timeouts simulados en los intentos 1–3 y camas libres en el cuarto. Próximas elegibilidades desde el POST de 1,034 s, 3,073 s, 7,149 s y 15,277 s. Marca local a 2,0776 s desde POST y 2,0669 s desde alta. Auditoría `1 = 0 + 1 + 0`. |
| Notificaciones simuladas | Tras un 503 y un acuse perdido, tres envíos del mismo cuerpo e ID produjeron un efecto en el receptor simulado. El cuerpo incluye `llamante` y prioridad `alta`. |
| Azure | La clave Ed25519 en `known_hosts` coincide con la huella facilitada. La política de red del entorno bloqueó la conexión SSH antes de autenticar. Configuración efectiva, contenedores, logs, espacio, memoria y outbox quedan pendientes de la consulta de solo lectura descrita en `DESPLIEGUE.md`. |

Los ensayos usaron SQLite temporal, datos sintéticos, JWT locales y transportes simulados. La medición histórica bajo contención sigue siendo **15/16** críticos bajo cinco segundos desde HTTP, con máximo **5,1032 s**, y **16/16** bajo cinco segundos desde persistencia. El ensayo individual de esta revisión no reproduce esa contención.

### Contratos contrastados y acuerdos pendientes

- **P01.** El OpenAPI describe `POST /v1/tokens` con `usuario` y `clave`, respuesta 200 con `token` y `expira_en`, y JWT RS256 de unos 900 s con `sub`, `rol` y `servicio`. La ciudad usa los roles `ciudadano`, `profesional`, `servicio` e `inspector`. P08 espera rol `servicio` para su cuenta y usó una cuenta sintética en pruebas. La implementación de Identidad de la carpeta visible en esta revisión contiene el dominio de ejemplo. El comportamiento de producción se apoya en el contrato y en la confirmación de Diego sobre los 15 minutos de solapamiento de claves.
- **P01 y cliente común.** El cliente renueva al entrar en los últimos 60 s de `expira_en`. Un 401 invalida la caché y la llamada siguiente pide otro token. `GET /.well-known/jwks.json` publica claves con `kid` y anuncia `max-age=600`. La caché local dura 600 s. Un `kid` desconocido fuerza una consulta y termina en 401 si la clave sigue ausente. Tras fallar el refresco se conservan las claves anteriores, se reintenta a los 30 s para claves conocidas y se sigue comprobando firma, `exp` y `sub`. Los mocks confirman rotación con claves solapadas, expiración y recuperación.
- **Propuesta para código común de P01.** Si falla transitoriamente la renovación anticipada, reutilizar el token anterior solo hasta su caducidad verificable y nunca tras un 401. Agrupar refrescos JWKS en curso, validar el tipo y presencia de `kid`, limitar consultas por claves desconocidas y mantener disponible el refresco ante rotaciones legítimas. Acordar un límite de caché obsoleta y una política de revocación. Probar tokens vigentes, expirados y rotaciones frecuentes. P08 sigue usando la implementación común.
- **P06.** `GET /v1/camas` admite `servicio` e `inspector` y devuelve, por ejemplo, `{"libres_por_planta":{"1":2,"2":2}}`. El adaptador acepta el mapa publicado. El OpenAPI define `POST /v1/ingresos` para rol `profesional` con `paciente` y `motivo`, ambos textos de 1 a 200 caracteres, y cabecera obligatoria `Idempotency-Key` de hasta 100 caracteres. El paciente se da de alta en P06 mediante su propio `id`. P08 no recibe ese ID en el alta del incidente. El contrato de ingresos señala 201 tras asignar cama con cobertura y 409 cuando no hay camas. La misma clave y cuerpo reproducen la respuesta. Un cambio de cuerpo con la misma clave produce conflicto.
- **P06 e ingreso.** El código y las ramas locales revisadas de camas y pacientes carecen de la ruta de creación de ingresos y no fijan el campo de referencia de su respuesta 201. El hook para `incidente.asignado` lanza `NotImplementedError` y la transacción común de recepción revierte la deduplicación. No consta una ruta específica de asignación al 112. El worker exige una referencia para confirmar, pero hoy la prueba de confirmación usa un resultado simulado. Se puede verificar idempotencia de la transición y del aviso local, y que un GET de camas no admite a ningún paciente. La idempotencia del ingreso exige el contrato y la implementación de P06. Quedan por acordar el actor profesional, paciente autorizado, referencia, correlación y respuesta repetible ante un acuse perdido.
- **P02.** Manuel aceptó el 11 de diciembre a las 14:54 el contrato propuesto por Jorge a las 14:46. El receptor de `incidente.asignado` usa `datos.llamante` como destinatario, `datos.incidente_id` como referencia y prioridad `alta`. Manuel confirmó que está implementado y probado, incluido HTTP 200 para un ID repetido con un solo efecto. Hacienda confirmó el 12 de diciembre a las 20:24 la entrega de un evento de su servicio a un buzón. La prueba real del P08 sigue pendiente de transporte protegido y autorización. [Acuerdo P02](INTERFACES.md#acuerdo-con-p02-notificaciones)
- **P02 y outbox.** P08 publica después de confirmar la asignación y guarda el evento en esa misma transacción. Su ID es estable en cuerpo y cabecera de idempotencia durante todos los reintentos. Dos emisores pueden leer la misma fila antes del acuse. Que el buzón reciba un solo efecto depende de la deduplicación transaccional del receptor. Los reintentos del outbox y la prioridad de la cola de entrega son mecanismos distintos.
- **Transporte.** P01 tiene HTTPS en el inventario disponible. P02 y P06 figuran con HTTP. No se encontró una URL HTTPS o red privada publicada para P02/P06 en el material consultado. El cambio P08 admite destinos vacíos y exige HTTPS antes del envío autenticado. La excepción de Identidad se limita a los nombres locales del simulador y a su clave sintética. Cualquier alternativa privada debe acordarse con los responsables y el profesor.
- **Profesor.** Sigue pendiente la decisión sobre el 202 para todas las altas pendientes o solo en modo degradado, y sobre la acción y acuse que acreditan un escalado operativo. El endpoint vigente devuelve 201. Se mantienen los resultados medidos y la coordinación con Jorge.

### Acuerdo actualizado con Hospital · 17/12/2026

La confirmación de Andrea y Kevin sustituye el acuerdo histórico anterior. P08 consulta `GET /v1/camas` con su token de servicio. Hospital propone que su personal tramite el ingreso. Su contrato de `POST /v1/ingresos` exige rol `profesional`, recibe `{paciente, motivo}`, exige `Idempotency-Key` y devuelve HTTP 201 con `{id, paciente, id_cama, planta, estado, cobertura, creado}`. `paciente` es el `sub` de Identidad de un paciente previamente registrado. P08 no invoca ese endpoint.

Tras una asignación confirmada, P08 puede guardar en el outbox un aviso `incidente.asignado` para Hospital con `incidente_id`, `llamante`, `gravedad` y `prioridad`. Conserva su ID, fecha, cuerpo y clave en los reintentos. El receptor registra el aviso sin crear ingresos ni ocupar camas. Los avisos de P06 requieren habilitación explícita y una base HTTPS autorizada para salir. La recepción común existe en `main`, donde el hook P06 aún lanza `NotImplementedError`. La [PR #117 de Hospital](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/117) contiene un hook que guarda el aviso por ID. Falta verificar qué revisión se sirve, el token admitido, el canal HTTPS y los acuses de primera entrega y repetición.

El ensayo local con SQLite temporal comprobó el mapa de camas, su validación, los fallos y la recuperación del circuito con HTTP simulado. La disponibilidad deja al incidente pendiente. Una confirmación simulada desde el worker encoló un aviso por destino habilitado en la transacción de asignación. Un error al guardar uno de los avisos revirtió esa transacción. Con 503 y pérdida del acuse se repitió el mismo sobre y la misma clave, y el receptor simulado registró un único aviso. También se comprobó que la opción deshabilitada o una base HTTP retienen los avisos P06 y dejan funcionar P02. No se conectó con Hospital ni se usaron datos o credenciales reales. Con Python 3.12.16 pasaron 98 pruebas de integración, 167 de E11 y 403 de la suite general. Las tres ejecuciones registraron la advertencia conocida de Starlette TestClient.

La revisión independiente de la combinación local con la limpieza #110 reprodujo **167 E11 y 403 generales**. Se trataron como errores las excepciones de hilos y solo apareció la advertencia conocida de Starlette TestClient. No se repitieron los ensayos Docker. Los dos [checks de la revisión original de #120](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/120/checks) correspondían a `dedaff0`. La actualización de la PR requiere checks propios antes de fusionarse.

La rama de Hospital `e08/crear-ingresos-17dic` implementa el 201 con el `id` del ingreso y una cama, exige la clave de idempotencia y busca al paciente registrado. Se inspeccionó su código. Quedan pendientes comprobar qué revisión está desplegada, obtener un ID real de ingreso sintético y acordar su correlación con el incidente por un canal de confirmación autorizado.

La [ficha del profesor](../../../docs/fichas/P08_emergencias.md) exige consultar camas **y** asignar con P06, conservar y reintentar en degradado y asignar o escalar los críticos en menos de 5 s. El acuerdo cubre la consulta y el aviso en local. Sigue pendiente acordar y probar la confirmación correlacionada de asignación, y demostrar con el criterio del profesor la asignación o el escalado a tiempo. El acuse del aviso solo acredita su registro. [Contrato y criterios para la prueba conjunta](INTERFACES.md#acuerdo-actualizado-con-p06-hospital)

### Contraste de Discord del 14 de diciembre

- **Repositorio.** Tras el `git fetch origin` desde el Mac, la rama de Miguel incorporó `origin/main` en `40b47d8` sin conflictos. La PR #66 publica la IP de P08 en el inventario. La PR #67 actualiza la URL de Banco y la PR #62 incorpora las copias de SQLite de Aseguradora. Los cambios conservan las URLs HTTP de P02 y P06 y el código de P01, P02 y P06 de la base anterior.
- **P01.** El README de `Parte-01` contiene la cuenta solicitada. El código de esa rama conserva un prototipo con `/Tokens`, `username` y `password`; el contrato público de `/v1/tokens` y la confirmación de Diego especifican `usuario` y `clave`. P08 implementa este último contrato. Diego confirmó `iat` y `exp` en tiempo UNIX, unos 15 minutos de vigencia, 15 minutos de solapamiento JWKS y `servicio` igual al usuario sin el prefijo `servicio-`. La cuenta real se validó después desde Azure, según la [confirmación de Jorge](EVIDENCIAS.md#confirmación-posterior-de-jorge-y-verificación-de-la-entrega).
- **P06.** La referencia revisada implementa `POST /v1/pacientes` con `id`, `nombre` y `poliza`, rol `servicio`, `Idempotency-Key` y HTTP 201. Las ramas revisadas de camas y pacientes carecen de un flujo de admisión autorizado para el 112. Andrea mantiene ingresos y pidió esperar a concretar los datos del evento. Kevin mantiene pacientes, historia y el consumidor del evento. El 12 de diciembre a las 21:07, Aseguradora informó de una página React en la IP publicada y HTTP 404 en `/info`. Es un reporte de ese momento, sin comprobación posterior del P08. Conservar Hospital desactivado y el procesamiento degradado.
- **Pruebas dirigidas.** 21 superadas para el outbox de P08, el rechazo de HTTP en el arranque, la recuperación degradada y las rutas de camas y pacientes de P06. Una advertencia conocida de Starlette TestClient. Las pruebas de renovación y JWKS de la sesión anterior siguen como evidencia del código local.

### Verificación tras incorporar `40b47d8`

| Comprobación local | Resultado |
| --- | --- |
| Pytest con `tests/test_e11_*.py` | 100 superadas |
| Suite completa de pytest | 317 superadas |
| Sintaxis del diagnóstico de Azure con `bash -n` | Correcta |

Cada ejecución de pytest emitió una advertencia de deprecación de Starlette TestClient. El diagnóstico de Azure se comprobó únicamente de forma local.

## Correcciones tras la revisión de la PR #73

Las pruebas de integración fijan una Identidad HTTPS sintética, una ciudad vacía y destinos de Hospital y Notificaciones desactivados por defecto. Los casos que necesitan una dependencia la configuran y simulan de forma explícita. El bloqueo de HTTPX y la barrera del emisor común se mantienen.

| Ejecución local de pytest | Resultado |
| --- | --- |
| `tests/test_e11_integraciones_miguel.py` con Identidad, Hospital y Notificaciones HTTP heredados del entorno | 30 superadas en 0,55 s |
| `tests/test_e11_*.py` | 100 superadas en 15,67 s |
| Suite completa | 317 superadas en 36,92 s |

Las tres ejecuciones emitieron una advertencia de deprecación de Starlette TestClient.

### Medición de escalado

`pruebas/medir_escalado.py` usa `https://notificaciones.invalid`. Cada réplica bloquea resolución DNS y conexiones de red y hace fallar la ejecución si se intenta usarlas. Los escenarios integrados simulan las llamadas de Hospital y Notificaciones en memoria. Las cuatro ejecuciones terminaron sin intentos de red detectados.

| Argumentos del medidor | Bloqueo real (s) | Marca desde el alta, mediana / máximo (s) | Visible desde la persistencia, máximo (s) | Visible desde el envío HTTP, máximo (s) | Críticos fuera de plazo desde HTTP |
| --- | ---: | ---: | ---: | ---: | ---: |
| `--retencion 0.65` | 0,6548 | 3,4390 / 3,5369 | 3,5338 | 4,2178 | 0 de 16 |
| `--escenario hospital-lento --retencion 0.65` | 0,6506 | 3,0311 / 3,5125 | 3,5102 | 3,9292 | 0 de 16 |
| `--escenario hospital-caido --retencion 2.45` | 2,4541 | 2,05715 / 2,0771 | 2,0797 | 5,2756 | 2 de 16 |
| `--escenario notificaciones-caidas --retencion 0.65` | 0,6539 | 2,0832 / 2,0995 | 2,1011 | 3,3758 | 0 de 16 |

Los dos incumplimientos fueron `con-bloqueo-0-critico-01` (5,2756 s) y `con-bloqueo-1-critico-01` (5,1709 s). La medición desde HTTP incluye la espera para persistir el alta. Cada ejecución devolvió 129 altas HTTP 201, 128 IDs únicos, 16 críticos escalados y la recuperación de una reserva en el segundo intento. En la caída de Notificaciones quedaron 112 asignaciones y 112 avisos de outbox pendientes, con 232 fallos de envío simulados. Las otras ejecuciones conservaron los 128 incidentes pendientes y cero asignaciones.

### Ciclo de vida y Compose

`docker compose config --format json`, ejecutado con Compose v2.40.3 y un entorno sintético, resolvió dos réplicas API con `web:app --lifespan on`, `operacion worker`, `operacion vigilante` y `/data/servicio.db` en el volumen `datos` compartido.

En procesos ASGI locales independientes, `web:app` rechazó individualmente las URLs HTTP sintéticas de Identidad, Hospital y Notificaciones antes de llamar a `eventos.arrancar_envio()`. Con las tres URLs HTTPS, el outbox arrancó y `/salud/listo` devolvió HTTP 200. Al lanzar `app.main:app` directamente, con el dominio P08 y Notificaciones HTTP, el outbox arrancó y la misma sonda devolvió HTTP 200. El cargador común importa el dominio, mientras que el ciclo de vida protegido se instala al importar `web`. El procedimiento obligatorio para P08 está en [DESPLIEGUE.md](DESPLIEGUE.md).

En un ensayo local de `operacion worker` con un incidente por ejecución y acceso a red bloqueado, Hospital HTTP produjo `hospital_transporte_inseguro` e Identidad HTTP produjo `identidad_transporte_inseguro`, ambos sin solicitar un token ni consultar camas. Con los dos destinos HTTPS se registraron un `POST /v1/tokens` y un `GET /v1/camas` simulados en memoria, con resultado `sin_camas`.

En una VM Debian local con Docker Engine 29.10.2, Compose v5.8.1 y una red interna, se construyó la imagen y se arrancaron API, worker y vigilante con los destinos HTTPS sintéticos. `docker inspect` confirmó `web:app --lifespan on` en ambas réplicas, las dos quedaron saludables y ambas devolvieron HTTP 200 en `/salud/listo`. Un proyecto separado con Notificaciones HTTP registró `URL_NOTIFICACIONES debe usar HTTPS o estar vacía` en las dos réplicas, que no quedaron listas durante el ensayo. En ese proyecto, un worker iniciado con Hospital HTTP registró `hospital_transporte_inseguro` al procesar un incidente sintético. Se detuvieron los contenedores de ambos proyectos al terminar.

## Compatibilidad con el catálogo de la ciudad

Validación del 14 de diciembre de 2026 sobre la rama `p08/compatibilidad-transporte-miguel`, basada en `54f4608`. Los ensayos emplearon datos sintéticos, SQLite temporal y dependencias simuladas.

| Suite local (Python 3.12.16) | Superadas | Fallidas | Omitidas |
| --- | ---: | ---: | ---: |
| `tests/test_e11_integracion_miguel.py tests/test_e11_integraciones_miguel.py` | 62 | 0 | 0 |
| `tests/test_e11_*.py` | 121 | 0 | 0 |
| Repositorio completo | 339 | 0 | 0 |

Cada ejecución emitió una advertencia de deprecación de Starlette TestClient. Las pruebas verifican HTTP y HTTPS para Hospital y Notificaciones, Bearer, rechazo de Identidad HTTP, destinos ajenos al catálogo y respuestas 307 sin seguir la redirección. El outbox deja pendiente un evento rechazado y conserva el cuerpo y el ID de idempotencia durante los reintentos, incluido el caso de acuse perdido.

### Dos réplicas con el override

En una VM Debian con Docker Engine 29.10.2, Compose v5.8.1 y una red interna, la configuración efectiva mostró dos API con `web:app --lifespan on`, el volumen `datos` y el catálogo sintético montado en solo lectura. Tanto con las bases HTTP heredadas del catálogo como con sus variantes HTTPS, se obtuvieron 2 de 2 réplicas saludables, HTTP 200 en `/salud/listo` en cada réplica y worker y vigilante en ejecución. En proyectos separados, ambas réplicas rechazaron una base HTTP de Identidad y ambas rechazaron una base HTTPS de Notificaciones ajena al catálogo. Los proyectos de ensayo se retiraron al terminar.

### Escalado local

Se ejecutó `pruebas/medir_escalado.py` con los argumentos de la tabla. El medidor bloquea DNS y conexiones salientes en cada proceso, ejecuta dos réplicas y recupera una reserva en el segundo intento después del reinicio. Cada escenario persistió 128 incidentes únicos, con 129 respuestas HTTP 201 por una repetición idempotente y 16 críticos escalados.

| Argumentos | Bloqueo real (s) | Marca desde el alta, mediana / máximo (s) | Visible desde persistencia, máximo (s) | Visible desde envío HTTP, máximo (s) | Incumplimientos desde HTTP |
| --- | ---: | ---: | ---: | ---: | ---: |
| `--retencion 0.65` | 0,6532 | 3,49025 / 3,5588 | 3,5555 | 4,2062 | 0/16 |
| `--escenario hospital-lento --retencion 0.65` | 0,6549 | 3,05895 / 3,5448 | 3,5460 | 4,3922 | 0/16 |
| `--escenario hospital-caido --retencion 2.45` | 2,4558 | 2,0617 / 2,1053 | 2,1102 | 5,0582 | 1/16 |
| `--escenario notificaciones-caidas --retencion 0.65` | 0,6526 | 2,0148 / 2,0651 | 2,0686 | 3,3370 | 0/16 |

El caso `con-bloqueo-1-critico-01` excedió los 5 s desde el envío HTTP y quedó visible 2,0785 s después de persistirse. Los cuatro escenarios cumplieron el plazo desde persistencia para los 16 críticos de cada ejecución. La caída de Notificaciones produjo 112 asignaciones simuladas, 112 avisos pendientes y 222 fallos de envío simulados. Los otros escenarios conservaron los 128 incidentes pendientes. Sigue pendiente acreditar el escalado operativo y validar Hospital y Notificaciones en un ensayo autorizado.

## Correcciones de transporte tras la revisión de la PR #79

Validación del 14 de diciembre de 2026 en `p08/compatibilidad-transporte-miguel`, a partir de `fd8406c` y con `origin/main` en `54f4608`. Se usaron datos sintéticos, SQLite temporal y transportes simulados.

| Pruebas | Superadas |
| --- | ---: |
| `tests/test_e11_integraciones_miguel.py` y `tests/test_e11_integracion_miguel.py` | 93 |
| `tests/test_e11_*.py` | 152 |
| Suite completa | 370 |

Las tres ejecuciones terminaron sin fallos y emitieron una advertencia de deprecación de Starlette TestClient. Las pruebas cubrieron el host y puerto de Identidad, la ausencia de esa entrada en el catálogo, las redirecciones de la emisión de tokens y de las peticiones con Bearer y las combinaciones HTTP/HTTPS del worker y el outbox. Con cada variante de `HTTP_PROXY`, `HTTPS_PROXY` y `ALL_PROXY` en mayúsculas y minúsculas se comprobó que HTTPX no creaba un transporte por proxy. El transporte directo conservó la verificación del certificado y del nombre del servidor.

En una VM Debian local con Docker Engine 29.10.2 y Compose v5.8.1 se construyó la imagen y se usó el override de P08 en una red interna. Con catálogos que publicaban Hospital y Notificaciones en HTTP y en HTTPS, ambas réplicas quedaron saludables y devolvieron HTTP 200 en `/salud/listo`. El worker consultó camas para un incidente sintético, el outbox marcó el aviso como enviado tras el acuse simulado y el vigilante permaneció en ejecución. La configuración efectiva fijó `CIUDAD_JSON=/app/ciudad.json` pese al valor alternativo del archivo de entorno. Los mocks confirmaron la emisión de tokens solo en Identidad HTTPS y la entrega directa a las bases autorizadas con las seis variables de proxy presentes.

En cuatro proyectos de rechazo, las dos réplicas se negaron a arrancar con Identidad HTTP, un host alternativo, un puerto alternativo o una sustitución HTTP para Notificaciones publicadas en HTTPS. Los proyectos y volúmenes del ensayo se retiraron al terminar. La validación queda circunscrita a los servicios simulados.

### Consulta JWKS directa en P08

Validación del 14 de diciembre de 2026 a partir de `d99a1ed`. La regresión arranca `web:app` con las variables de proxy en mayúsculas y en minúsculas en procesos separados. En ambos casos se observó un único transporte directo con verificación de certificado y nombre de servidor. Auditoría, panel, incidentes y eventos compartieron una única consulta JWKS simulada. Las pruebas verificaron la rotación con claves solapadas, la retirada de una clave al refrescar, la caducidad de tokens y la conservación de claves conocidas durante una caída de Identidad.

| Pruebas | Superadas |
| --- | ---: |
| `tests/test_e11_integracion_miguel.py` y `tests/test_e11_integraciones_miguel.py` | 94 |
| `tests/test_e11_*.py` | 153 |
| Suite completa | 371 |

Las tres ejecuciones terminaron sin fallos y emitieron la advertencia conocida de Starlette TestClient. Las pruebas de transporte confirmaron HTTP para Hospital y Notificaciones cuando el catálogo lo autoriza, así como el rechazo de HTTP cuando publica HTTPS. También se ejecutaron las dos demostraciones del profesor y el medidor local con Notificaciones simuladas en caída. Las verificaciones usaron datos sintéticos, SQLite temporal y servicios simulados.

## Preparación de la entrega del 14 de diciembre

La sección [Entrega y requisitos abiertos](#entrega-y-requisitos-abiertos) enlaza la verificación y los acuerdos pendientes. Sobre `ba7ac5b` se ejecutó la suite general con Python 3.12.16 y se superaron 388 pruebas. [CI del commit base](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49377880610)

La construcción y el ensayo de la candidata usaron Docker Engine 29.10.2 y Compose v5.8.1 en una VM Debian con un proyecto aislado. Las dos réplicas devolvieron `200` en ambas rutas de salud y levantaron worker y vigilante. Por nginx se observó `200` en salud, información y métricas, y `401` sin token en panel y auditoría. El worker reintentó con Hospital desactivado y el vigilante registró la marca del crítico sintético. Se verificó el resumen de logs y el ensayo de copia en una base temporal dentro de la imagen. Se retiraron los contenedores y el volumen del ensayo.

La repetición de la demo de Hospital devolvió `201` en el alta y en el replay. El GET conservó el estado `recibido`. El cuarto intento encontró camas libres y la marca local fue visible a 2,0492 s desde el POST. El [guion de defensa](DEMO_PRO.md) conserva los pasos y las [mediciones de entrega](#mediciones-de-entrega-bajo-contención-sqlite) registran los siete escenarios de carga.

## Azure · 14 de diciembre de 2026

Diagnóstico de solo lectura entre las 21:34 y las 21:38 UTC, tras actualizar `origin`. Se verificó el acceso SSH a la máquina asignada.

| Comprobación | Resultado observado |
|---|---|
| Revisión efectiva | La etiqueta OCI, la versión configurada y `GET /info` coincidieron en `efe1f642189d082712055f5f66adf78b43cf3cbe`, merge de la PR #79 e incluido en `origin/main`. Las dos API, el worker y el vigilante compartían la misma imagen. Los hashes de 26 fuentes Python en la imagen coincidieron con Git. |
| Réplicas y nginx | Ambas réplicas estaban `healthy`. Cada una devolvió HTTP 200 en `/salud/vivo` y `/salud/listo` antes y después de la recreación observada. Los cinco últimos healthchecks Docker inspeccionados por réplica terminaron con código 0, con intervalo configurado de 5 s. A través de nginx, tanto por localhost como por la IP publicada, salud, `/info` y `/metricas` devolvieron 200. |
| Worker, vigilante y SQLite | Ambos procesos estaban activos, con el punto de entrada esperado, sin reinicios dentro de sus contenedores actuales y sin sonda Docker propia. Las dos réplicas y ambos procesos montaban el mismo volumen de datos. SQLite estaba en WAL. Los recuentos de incidentes, filas de cola, intentos, marcas de escalado y eventos de outbox eran cero. Los logs de worker y vigilante estaban vacíos en las ventanas consultadas. Con esa cola no se pudo observar una asignación ni un escalado. |
| Endpoints protegidos | `GET /v1/panel`, `GET /v1/auditoria` y `GET /v1/incidentes/{id}` devolvieron 401 sin token. OpenAPI publicó esos tres GET y los POST de alta y eventos. Solo se hicieron peticiones GET. |
| Métricas y logs | En la muestra pública anterior a la recreación, `/metricas` informó 280 peticiones, 0 errores 5xx, p50 de 1,3 ms, p99 de 5,7 ms y 0 eventos pendientes. En una muestra posterior informó 23 peticiones, 0 errores 5xx, p50 de 1,1 ms, p99 de 2,1 ms y 0 pendientes. Cada muestra refleja el proceso que atendió la consulta. Se observaron logs JSON con respuestas 200 de ambas API. El extracto disponible de nginx contó 47 respuestas 2xx, cuatro 4xx y ninguna 5xx. |
| Dependencias | En esta captura, Identidad estaba configurada con HTTPS. Hospital y Notificaciones tenían configuraciones vacías. La comprobación de Identidad comunicada por Jorge fue posterior. |

El historial de Docker registró la recreación ajena al diagnóstico de ambas API y de los dos procesos de fondo entre las 21:35:53 y las 21:36:02 UTC. Las API nuevas arrancaron a las 21:35:56 y worker y vigilante a las 21:36:02, con el mismo SHA. Nginx conservó su hora de arranque. Las peticiones puntuales acreditan salud antes y después de la recreación. Queda por confirmar quién la inició y si hubo interrupción durante el cambio.

Queda acreditar el recorrido de un incidente sintético con credenciales de prueba y dependencias autorizadas, la sonda de ciudad de 2 s, el plazo crítico y la continuidad y restauración en un entorno autorizado. Durante el diagnóstico no se escribieron datos de producción, no se generó carga de prueba y no se aplicó ningún despliegue.

### Confirmación posterior de Jorge y verificación de la entrega

| Comprobación | Resultado | Fuente |
|---|---|---|
| P01 · Identidad | La integración funciona desde Azure. `POST /v1/tokens` devolvió HTTP 200. Jorge verificó la firma del JWT con RS256 y la clave publicada en JWKS, el rol `servicio` y la vigencia de 15 minutos. Confirmó que la credencial correcta está aplicada en producción. | Comunicado por Jorge. |
| Azure · Estado de la máquina | Continúa desplegado `efe1f64`, con cinco contenedores activos, dos réplicas saludables y la base de datos SQLite íntegra. | Comunicado por Jorge. El diagnóstico anterior ya había observado los cinco contenedores, la salud de ambas réplicas y lecturas SQLite en WAL. La integridad de SQLite corresponde a la comprobación comunicada por Jorge. |
| Azure · Comprobación pública posterior | Los GET de `/info` y `/salud/listo` devolvieron HTTP 200. `/info` confirmó el SHA completo `efe1f642189d082712055f5f66adf78b43cf3cbe` y `/salud/listo` devolvió el estado `listo`. | Comprobación directa por nginx, sin autenticación. |
| P02 · Notificaciones | Prueba de idempotencia preparada. La ejecución con el servicio real sigue pendiente. | Comunicado por Jorge. |
| P06 · Hospital | Integración real pendiente. | Comunicado por Jorge. |

La verificación directa para esta actualización abarcó los GET públicos del P08, la suite local y GitHub Actions. En la revisión documental anterior, `94bd489`, pasaron las 153 pruebas del P08 y ambos workflows terminaron correctamente, incluida la suite general y la construcción Docker. [CI de la PR](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49400113165) · [CI del push](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49400098142)

## Candidata local del 15 de diciembre de 2026

Base `87067eb` con PR #91. Copia aislada, macOS x86_64, Python 3.12.10, SQLite temporal y dependencias sintéticas. La actualización remota falló por las restricciones de red y escritura de metadatos Git del entorno original. Se usó la referencia local de `origin/main` en ese SHA. Azure conserva la revisión histórica `efe1f64`, cuya evidencia está en las secciones anteriores.

### Contención y replays

Se ejecutó el mismo `medir_replay.py --retencion 2.45` en la base y en la candidata, alternando tres veces. Se envían en paralelo un replay de un crítico confirmado y un crítico nuevo. Ambas peticiones devolvieron 201. En cada ejecución quedaron dos incidentes. Los intervalos son mínimos y máximos observados, en segundos desde el POST.

| Revisión | Replay | Alta nueva | Replays contestados antes de soltar el escritor |
| --- | ---: | ---: | ---: |
| `87067eb` | 2,5479–2,6373 | 2,5362–2,6466 | 0/3 |
| Candidata | 0,0089–0,0100 | 2,5220–2,5529 | 3/3 |

En el escenario integrado con Hospital caído, se alternaron dos corridas por revisión con el mismo `medir_escalado.py --escenario hospital-caido --retencion 2.45`. El medidor conserva el instante del POST y sondea SQLite desde otra conexión hasta que ve el alta y la marca del vigilante.

| Revisión | Retención real (s) | Máximo desde persistencia (s) | Máximo desde HTTP (s) | Críticos a partir de 5 s desde HTTP |
| --- | ---: | ---: | ---: | ---: |
| Base 1 | 2,4529 | 2,1037 | 5,4464 | 3/16 |
| Base 2 | 2,4543 | 2,1059 | 5,3903 | 2/16 |
| Candidata 1 | 2,4554 | 2,0725 | 5,5215 | 3/16 |
| Candidata 2 | 2,4551 | 2,0433 | 5,1817 | 1/16 |

La candidata reduce la contención provocada por replays y conserva la prioridad y los tiempos del vigilante. La muestra integrada varía entre ejecuciones y no demuestra mejora general del peor caso desde HTTP. La marca observada es local. Con un escritor retenido, WAL permite consultar datos confirmados y el alta nueva no se puede confirmar hasta liberar ese escritor.

La prueba local de outbox acumuló 21 filas para un destino desactivado antes de un aviso de un destino activo. El aviso activo salió en el primer lote. Las filas desactivadas conservaron ID, cero intentos y la disponibilidad inicial. Al reactivar el destino en el simulador, se entregaron en lotes de 20 y 1 con los IDs originales. El escenario con Notificaciones simuladas en caída mantuvo 112 asignaciones y 112 avisos pendientes, con 16 incidentes pendientes y 128 en total.

Con `medir_replay.py --retencion 5.2`, el escritor seguía retenido **5,2003 s desde el POST nuevo**. El alta devolvió 201 a **5,2602 s** y el replay ya confirmado devolvió 201 a **0,0085 s**. Esto aísla un límite anterior al propio escalado: una cola de escritura o una política de vigilancia distinta no pueden hacer duradero el alta mientras se retiene el escritor. Para garantizar ese plazo ante bloqueos arbitrarios habría que cambiar la arquitectura de aceptación duradera o acordar una cota operativa verificable.

### Pruebas y demos verificadas

- **156 E11 y 391 pruebas generales**, con `PytestUnhandledThreadExceptionWarning` tratado como error. Ambas ejecuciones conservaron la advertencia conocida de Starlette TestClient.
- **Prioridad.** Entre 500 avisos leves, la primera reserva fue la de gravedad 5 y la segunda la del leve más antiguo. La asignación simulada se observó a 0,0137 s desde el POST. Auditoría **501 = 1 + 500 + 0**.
- **Modo degradado.** Alta y replay 201 con el mismo ID. Tres timeouts sintéticos y una consulta posterior con camas libres dejaron el estado en `recibido`. Marca local a 2,0178 s desde POST. Auditoría **1 = 0 + 1 + 0**.
- **Restauración.** Integridad OK, tres incidentes y un evento. Replay 201, reserva recuperada en el segundo intento y reenvío simulado con el ID original.
- **Continuidad.** Ensayo de sustitución de proceso y recuperación de reserva completado con el medidor. El script Docker local pasó sintaxis y validación de Compose, incluso con un perfil de Compose heredado y una clave de prueba exportada. La prueba con contenedores se completó más adelante desde Terminal. Ver [los tres ensayos locales](#tres-ensayos-docker-de-continuidad). La lectura de los cinco contenedores desplegados corresponde a las verificaciones previas de Azure.

Las dos regresiones específicas fallaron en `87067eb` con los mismos casos nuevos. El replay devolvió 503 con el escritor activo y el aviso habilitado quedó fuera del primer lote. Ambas pasaron en la candidata.

### Incidencia en el ensayo Docker local de la PR #92

Jorge ejecutó `ensayar_replicas.sh` desde Terminal sobre `91e3104`, en el proyecto aislado `p08-replicas-yycf1shj`. Informó de que se construyó la imagen, arrancaron los cinco contenedores, las dos API estaban saludables y los cuatro endpoints devolvieron 200 en la primera ronda. A continuación apareció un **504 Gateway Timeout** y el script detuvo el proyecto de ensayo. La primera ronda acreditó el arranque. Esa ejecución se detuvo antes de completar la verificación de continuidad, persistencia y recuperación.

El script original dejaba de imprimir tras el primer fallo y no etiquetaba la fase ni la ruta antes de cada sonda. La versión de diagnóstico muestra fase y ruta, el código HTTP, el estado e IP de cada réplica y, en caso de fallo, la resolución de `api`, una sonda directa desde nginx y los logs de nginx y API. Mantiene el límite de tiempo y falla si cualquier ruta deja de devolver 200. Se validaron sintaxis, configuración Compose de la base y la candidata y el diagnóstico de un 504 simulado. En los logs reales aportados por Jorge, un proceso de la segunda API falló durante `PRAGMA journal_mode=WAL` con `database is locked`. El supervisor de Uvicorn reinició el proceso y la API 2 aún no estaba disponible cuando el ensayo detuvo la API 1. Nginx respondió 504 al GET de `/salud/vivo`. El entorno de Codex no tiene acceso al socket de Docker Desktop.

### Corrección del arranque concurrente

Sobre diez bases nuevas, seis procesos sincronizados por barrera ejecutaron la misma inicialización anterior. De los 60 arranques, **21** fallaron con `SQLITE_BUSY` al activar WAL y **39** completaron el esquema. La inicialización anterior era idéntica en la base `87067eb` y la candidata `91e3104`.

Con la corrección `4bc7a73`, el mismo ensayo completó **60 de 60** arranques. La API, el worker y el vigilante habilitan WAL y crean el esquema común y el de P08 en una sola transacción. Se repiten solo `SQLITE_BUSY` y `SQLITE_LOCKED` con un presupuesto total de contención de 10 s, el que ya tenía la conexión común. Cada intento libera su conexión. Un fallo persistente se propaga. Un error de esquema revierte la transacción y se comunica inmediatamente.

- **Regresión integrada.** Tres bases nuevas con cuatro ciclos ASGI, un worker y un vigilante arrancando a la vez. Comprobados los endpoints directos de salud, WAL, integridad, claves foráneas y esquema.
- **Contención y errores.** Una lectura abierta en modo rollback bloqueó WAL hasta agotar deliberadamente un plazo reducido. Otra ejecución recuperó el arranque al liberar ese mismo bloqueo. Una sentencia inválida dejó la base sin tablas parciales.
- **Suite y restauración.** 161 E11 y 396 generales. La restauración conservó tres incidentes y un evento, devolvió el replay 201 y recuperó una reserva en el intento 2.
- **Docker.** El ensayo verifica las dos API y sus dos workers antes de detener una réplica y repite la verificación tras el reinicio. El bucle de tres ensayos crea un proyecto y una SQLite nuevos por ejecución. Compose se validó. El primer build desde Codex falló al escribir los metadatos de Buildx. La continuidad a través de nginx y la persistencia tras la recuperación se comprobaron en los ensayos desde Terminal que se detallan a continuación.


### Tres ensayos Docker de continuidad

Jorge ejecutó los tres ensayos completos desde Terminal en Docker Desktop sobre `0b4f3c8`. Cada ejecución usó un proyecto separado, SQLite nueva y un único incidente sintético. Se contrastó el resumen aportado con las comprobaciones del guion versionado.

| Proyecto | Arranque | HTTP por nginx con dos API, una detenida y tras recuperar | Persistencia e integridad |
| --- | --- | --- | --- |
| `p08-replicas-wpa9pm86` | 5 contenedores, 2 API saludables, 2 workers por API | 4/4 HTTP 200 en cada fase | Incidente conservado y SQLite íntegra |
| `p08-replicas-rhvgvtsf` | 5 contenedores, 2 API saludables, 2 workers por API | 4/4 HTTP 200 en cada fase | Incidente conservado y SQLite íntegra |
| `p08-replicas-skdsebcg` | 5 contenedores, 2 API saludables, 2 workers por API | 4/4 HTTP 200 en cada fase | Incidente conservado y SQLite íntegra |

Las sondas fueron `/salud/vivo`, `/salud/listo`, `/info` y `/metricas`. Ninguna devolvió 504. El guion lee el mismo ID en la API superviviente y en las dos API tras el reinicio, y exige `PRAGMA integrity_check = ok` en esas lecturas. Se conservaron los tres volúmenes del ensayo. El resultado acredita continuidad en las sondas observadas ante la caída de una réplica local. Quedan fuera de esta prueba el despliegue en Azure, la sonda de ciudad de dos segundos y las integraciones reales con Hospital y Notificaciones.

### Seguimiento del 502 tras sustituir réplicas

Miguel informó de **502 en 2 de 4 ensayos Docker** tras recuperar ambas réplicas de la PR #92. El upstream anterior resolvía `api` al cargar nginx. Los cambios de IP de Docker son una explicación compatible con el fallo observado. La corrección P08 `8a07c91` fija nginx en `1.27.5-alpine`, usa una zona compartida y resuelve dinámicamente `api` mediante el DNS interno del proyecto, con validez de un segundo. El guion imprime y comprueba la versión del binario durante el ensayo. [Resolución dinámica de upstreams](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#resolve)

La comprobación de configuración y las suites locales pasaron (**162 E11 y 397 generales**). Una prueba compara las directivas de P08 con las comunes y acredita que se conservan balanceo, límites, cabeceras, timeouts y la política de reenvío. El ensayo Docker preparado compara un control estático con diez proyectos dinámicos. Los reemplazos reciben IP distintas mientras las antiguas siguen asignadas. El guion comprueba salud y persistencia, registra 502, 504 y otros resultados durante la retirada, y exige recuperar los cuatro endpoints sin reiniciar nginx. El sandbox bloqueó el socket Docker antes del primer arranque. No hay resultados de ese control ni de los diez ensayos en este registro.

En el despliegue anterior de Azure, el monitor público registró respuestas correctas y errores de conexión durante la sustitución. Se recuperaron el script y su resumen agregado, sin las marcas de tiempo individuales. Se retiró la duración exacta del guion porque ese material no permite verificarla.

### Segundo diagnóstico de alta disponibilidad

El control estático reprodujo el fallo y la primera política DNS dinámica completó **2 de 10** ensayos. Ocho fallaron con un 504 al detener una réplica. En un fallo, nginx agotó el tiempo de conexión hacia la IP detenida aunque una sonda directa desde el mismo nginx a la superviviente devolvió 200.

Se recuperaron tres series del ensayo anterior. `p08-replicas.LmoqgP95` registró un 502 y un 504 en el control estático. `p08-replicas.Tf5msXsH` registró siete respuestas 200 y ningún error. `p08-replicas.BdMXekdo` registró cinco 200, **18 respuestas 502 y 3 respuestas 504**. Entre la primera sonda fallida y la primera 200 posterior se observaron 13 s según marcas UTC con resolución de un segundo. Esta medida pertenece al proyecto local y no es una duración exacta de corte ni una medición de Azure.

En nginx 1.27.5, la política anterior tenía conexión de 1 s, lectura de 2 s en salud y de 5 s en el resto, envío predeterminado de 60 s y ningún límite global explícito de tiempo o intentos para `proxy_next_upstream`. Los intentos efectivos estaban limitados por los peers de la selección inicial. Por tanto, el timeout de conexión agotado no demuestra que se hubiera agotado un presupuesto temporal global. El código de `least_conn` devuelve `NGX_BUSY` si la generación del grupo cambia entre la selección original y otra selección de esa petición. Es un mecanismo concreto de 502 durante un refresco. Para atribuir cada fallo histórico a ese mecanismo o al agotamiento de peers faltan trazas por petición. [Código de selección en nginx 1.27.5](https://github.com/nginx/nginx/blob/release-1.27.5/src/http/modules/ngx_http_upstream_least_conn_module.c#L90-L146) · [Política de reintentos de nginx](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_next_upstream)

La candidata reduce la conexión a 300 ms, permite iniciar hasta dos intentos en 1 s y excluye temporalmente un destino al primer fallo cuando quedan otros. Un 502/504 generado por nginx antes de un segundo puede iniciar una selección DNS independiente para GET/HEAD. Los timeouts ordinarios de lectura se mantienen. No se repiten POST ya enviados. El presupuesto de reintentos controla cuándo se empieza otro intento y no es un límite absoluto de duración de la respuesta.

El guion actualizado distingue recuperación de continuidad: registra versión, `nginx -T`, IP antiguas y nuevas, estados, intentos upstream, latencias y recuperación observada. Cualquier sonda fallida con una réplica disponible, o una sonda exitosa por encima de cinco segundos, invalida el ensayo candidato aunque vuelva a responder. Retiene el mismo volumen, comprueba el replay entre las réplicas y verifica el mismo nginx durante todo el ensayo. Compose se validó en los tres modos. Pasaron 163 pruebas E11 y 398 de la suite general con las excepciones de hilos tratadas como errores. El sandbox rechazó el socket Docker antes del primer arranque de esta candidata. Los resultados posteriores constan en [los ensayos de nginx sobre el SHA fusionado](#ensayos-de-nginx-sobre-el-sha-fusionado).

### Respuesta 429 con nginx real

Ensayo local del 16 de diciembre de 2026 sobre `25e4d60`, con nginx 1.27.5 Alpine, Docker Desktop 29.10.2 y contexto `desktop-linux`. Se montó la configuración P08 del commit en modo lectura. La API P08 real arrancó con una SQLite temporal, destinos sintéticos y una sola instancia en una red interna sin puertos publicados. El ensayo fijó `LIMITE_RPS=1` en la API para provocar su propio 429 con tres peticiones.

| Comprobación | Resultado |
| --- | --- |
| Ráfaga de peticiones a la API, zona `por_ip` (50/s, ráfaga 100) | 143 HTTP 200 y 241 HTTP 429 locales. La comprobación de recuperación devolvió 200. |
| Conexiones de la API, zona `conex_ip` | 50 peticiones retenidas llegaron al upstream y se completaron con 200. La 51.ª recibió 429 local. La siguiente volvió a recibir 200 tras liberarlas. |
| Ráfaga de salud, zona `salud_ip` (20/s, ráfaga 40) | 46 HTTP 200 y 98 HTTP 429 locales. La recuperación de salud y el control por la ruta de API devolvieron 200. |
| Conexiones de salud, zona `salud_conex` | 10 peticiones retenidas llegaron al upstream y se completaron con 200. La 11.ª recibió 429 local. Tras liberarlas, la ruta de salud devolvió 200. La ruta de API también devolvió 200 durante la saturación. |
| Sondas de salud | `/salud/vivo`, `/salud/listo`, `/info` y `/metricas` devolvieron 200 antes, durante la ráfaga de API, con sus 50 conexiones ocupadas y al final (16/16). |
| Respuestas 429 de la API | El middleware real devolvió 429 con su JSON y `Retry-After: 1`. Un endpoint de ensayo devolvió un JSON distintivo con `Retry-After: 7`. Nginx conservó ambos y registró `estados_upstream: 429`. |

Los **341 rechazos locales** devolvieron `Content-Type: application/json`, el error `demasiadas_peticiones`, el detalle `baja el ritmo` y `Retry-After: 1`. Las **616 respuestas** por nginx llevaron un único `X-Request-Id` de 32 hexadecimales, distinto en cada respuesta y presente en el registro de acceso. Los registros de nginx identifican las cuatro zonas de rechazo y muestran los campos de upstream vacíos para los 429 locales. El ID del 429 de control se comprobó también en el log de la API.

Para repetir desde la raíz del worktree, indicar una carpeta de salida nueva.

```bash
python3 app/src/11-Centro-de-emergencias-112/pruebas/ensayar_429_nginx.py \
  --contexto desktop-linux --evidencia /tmp/p08-429-terminal
```

El [script](pruebas/ensayar_429_nginx.py) conserva los cuerpos y cabeceras, los logs de nginx y API, `nginx -T`, las identidades de las imágenes y el resumen por fase. Se confirmó la retirada de los dos contenedores, la red y el volumen temporales.

En un entorno virtual aislado con Python 3.12.16 y las dependencias de `requirements.txt` instaladas desde paquetes binarios, pasaron **164 pruebas E11** y **399 pruebas generales**. Ambas ejecuciones trataron las excepciones no controladas en hilos como errores y registraron una advertencia de deprecación de Starlette TestClient. Los logs de pytest y las trazas Docker se conservaron localmente en `evidencias-25e4d60.tar.gz`.

## Preparación de Azure tras la PR #92 · 15 de diciembre de 2026

GitHub registró la fusión en `7fce239b32a12b0b14b9fdd097899f8bebc2a4bd` y los dos checks de la [PR #92](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/92) terminaron correctamente. Tras actualizar las referencias, `origin/main` apuntaba a esa revisión.

| Comprobación | Resultado |
| --- | --- |
| Azure, inventario mediante SSH | Cinco contenedores activos y dos API `healthy`. Las API, el worker y el vigilante seguían en `efe1f642189d082712055f5f66adf78b43cf3cbe`. El balanceador seguía en `nginx:1.27-alpine`. |
| Suite local de la revisión fusionada | 163 E11 y 398 generales superadas, con las excepciones de hilos tratadas como errores. Ambas suites emitieron la advertencia conocida de Starlette TestClient. |
| Restauración SQLite sintética | Integridad correcta. Auditoría `3 = 1 + 2 + 0`, replay HTTP 201, reserva recuperada en el segundo intento y reenvío del mismo ID de outbox. |
| Docker Compose v5.7.0 | Configuración sintética validada en los modos dinámico, estático y anterior. |
| Validaciones pendientes | El socket Docker y la sesión SSH operativa quedaron bloqueados desde el entorno de ejecución. Se completaron después la validación Docker y el despliegue desde Terminal. |

Comandos reproducibles desde la raíz de la revisión fusionada, con sus dependencias instaladas.

```bash
python3 -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning tests/test_e11_*.py
python3 -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
p=app/src/11-Centro-de-emergencias-112/pruebas
python3 -B "$p/ensayar_restauracion.py"
for modo in dinamico estatico anterior; do
  P08_DNS_CONTROL="$modo" bash "$p/ensayar_replicas.sh" --solo-config || break
done
P08_DOCKER_CONTEXT=desktop-linux bash "$p/ensayar_replicas.sh" --validar-ha
```

En esta fase inicial solo se leyó el inventario de Azure.


## Cierre del despliegue en Azure

El 16/12/2026 se sustituyó `efe1f64` por `7fce239b32a12b0b14b9fdd097899f8bebc2a4bd`. Fuente primaria local de Jorge, `resultado-azure-p08-pr92.log`, desde la línea de inicio de la operación que concluyó correctamente. Se contrastó con el inventario posterior por SSH y los scripts de preparación y cambio. Los registros privados están fuera del repositorio.

| Comprobación | Resultado y alcance |
|---|---|
| Horario UTC | Inicio 02:42:19 y confirmación 02:42:34. Los 15 s abarcan sustitución y verificaciones. La duración de la indisponibilidad queda sin determinar. |
| Inventario posterior | Nginx 1.27.5-alpine, dos API healthy, un worker de emergencias y un vigilante activos. Las cuatro imágenes de aplicación corresponden al SHA completo. Compose configura dos procesos por API. El estado running de los procesos de fondo, por sí solo, no prueba trabajo completado. |
| Rutas y revisión | El lanzador obtuvo HTTP 200 para /salud/vivo, /salud/listo, /info y /metricas vía nginx en la VM antes y después. /info confirmó el SHA. Jorge comunicó los cuatro 200 públicos. El entorno de revisión bloqueó las nuevas conexiones HTTP externas antes de recibir respuesta. |
| Datos | Copia por API de SQLite en archivo independiente, integridad correcta. Cero filas en incidentes, cola, idempotencia, outbox y eventos recibidos. Volumen p08_datos, credencial y catálogo conservados. Tras promover, integridad correcta, auditoría SQL 0 = 0 + 0 + 0 y outbox vacío. La comprobación de IDs se hizo sobre una base vacía. La evidencia con datos procede de la restauración sintética. |
| Rollback | Imágenes anteriores, ficheros Compose, entorno y huellas verificados. El flujo de reversión se probó con dobles locales y SQLite sintética. El cambio real terminó en la nueva versión. Una reversión reutiliza el volumen activo y exige reconciliar escrituras si se plantea restaurar una copia. |
| P01 real | Desde Azure, HTTPS POST /v1/tokens y GET /.well-known/jwks.json dieron 200. Se comprobó RS256, kid, firma, vigencia, sub de P08, rol servicio y servicio emergencias en memoria. Hospital y Notificaciones quedaron desactivados. |
| Secretos | Revisión de líneas añadidas al historial disponible de P08 y E11. Cero coincidencias de claves privadas, JWT completos o tokens GitHub según patrones. Las dos asignaciones literales largas de la variable de servicio identificadas eran sintéticas. El rastreo por patrones tiene cobertura limitada. |

### Disponibilidad y muestreo

El lanzador registró `GET /salud/listo` desde la VM a través del puerto 80. La primera columna de `ventana.tsv` es el inicio UTC, la segunda el estado (000 si no llegó HTTP) y la tercera la duración en segundos. La pausa de 0,5 s empieza **después** de cada petición y el timeout es de 2 s. El intervalo entre inicios varía. El entorno de revisión denegó la lectura remota del archivo.

Según el resumen de `ventana.tsv` comunicado por Jorge, se registraron **16 sondas fallidas consecutivas**. Transcurrieron **10,229 segundos** entre el inicio de la primera sonda fallida y el inicio de la primera sonda con HTTP 200 que siguió a la racha. El intervalo entre muestras deja indeterminados los instantes reales de caída y recuperación. Los 15 segundos entre el inicio de la sustitución y su confirmación abarcan también las verificaciones.

Estas muestras se tomaron desde la VM. La disponibilidad que puntúa el profesor se obtiene de la sonda externa de la ciudad, que consulta cada dos segundos.

### Ensayos de nginx sobre el SHA fusionado

Recuento del 16/12 sobre los informes `resultado-ha.json` de Jorge. Selección por VERSION de ensayo igual a `7fce239`. Se separó el control por la existencia de `nginx.anterior.conf`. Los totales se contrastaron con cada entrada de `sondas`. Para reproducir la medición en otro entorno se usa el comando `--validar-ha` del apartado anterior.

| Serie local | HTTP 200 | 502 | 504 | Otros | Máximo de una sonda (ms) | Rotación hasta estabilidad (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Control lJNjWfS6 | 34 | 1 | 1 | 0 | 1159,0 | 4648,5 |
| BjhkrwQK | 50 | 0 | 0 | 0 | 428,1 | 3535,1 |
| ClMt4uC6 | 49 | 0 | 0 | 0 | 312,2 | 3306,6 |
| jzWFJrnh | 50 | 0 | 0 | 0 | 479,9 | 3092,1 |
| Eqhjxo85 | 50 | 0 | 0 | 0 | 426,6 | 3043,7 |
| vsGQEEMZ | 50 | 0 | 0 | 0 | 426,2 | 3171,6 |
| aDzddsv2 | 49 | 0 | 0 | 0 | 457,8 | 3166,8 |
| yRYmahRB | 50 | 0 | 0 | 0 | 719,7 | 3815,8 |
| 972hKUYc | 49 | 0 | 0 | 0 | 426,3 | 3203,6 |
| QchruKAD | 50 | 0 | 0 | 0 | 601,0 | 3299,7 |
| F3ZM5DxL | 48 | 0 | 0 | 0 | 449,8 | 3326,9 |

- **Jorge**. 10/10 ensayos, 495/495 respuestas 200. Peor muestra 719,7 ms. De 3043,7 a 3815,8 ms entre inicio de rotación y estabilidad observada. Durante la rotación hubo una réplica disponible. Ese intervalo mide la recuperación de la topología.
- **Miguel**. Segunda validación independiente comunicada por el equipo, 10/10 y 509 respuestas 200, cero 502 y 504. Queda adjuntar sus trazas originales. Se presenta aparte porque las muestras pertenecen a ejecuciones distintas.
- **Control de Jorge**. 34 éxitos, un 502 y un 504. Las pruebas Docker usaron datos sintéticos, sustitución de IP y comprobaciones de continuidad, persistencia y recuperación. Estos datos pertenecen al laboratorio.

### Informe del 11 y rondas de ciudad

El 11 constan pruebas propias del núcleo y de integración. Faltan informe de la sonda, captura, hora y dictamen del ensayo del profesor. Tampoco consta una serie oficial de la ventana sin aviso o del final. El equipo debe incorporar los resultados originales al recibirlos. Cambios posteriores comprobables en el historial incluyen reducción de contención (`4c33b21`), arranque concurrente (`4bc7a73`), DNS dinámico (`8a07c91`) y nueva selección de lectura (`7fb02eb`). La causa acreditada de estos cambios procede de ensayos locales.

| Ronda | Conformidad | Disponibilidad, p99 y peor caída | Integridad y evidencia |
|---|---|---|---|
| 11, ensayo sin nota | Pendiente de informe | Pendiente | Adjuntar informe y cambios atribuibles al ensayo |
| 14–17, hora sin aviso | Pendiente | Pendiente | Conservar captura, totales y hora del incidente |
| 18, defensa | Pendiente | Pendiente | Adjuntar panel, dictamen de integridad y plazos |

[![CI del repositorio compartido](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml) · [Check 1](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49558510389/job/152591474871) · [Check 2](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49558491906/job/152591406329). Los checks corresponden a la PR 92. [Diez hitos y evidencias](#diez-hitos-del-profesor).

## Entrega y requisitos abiertos

- **Repositorio y defensa.** La PR #100 de documentación y la PR #101 del 429 están fusionadas. Verificad el acceso del profesor y coordinad `pe3-final` en el repositorio compartido. El enunciado original fijaba las 09:00. El equipo trabaja con la ampliación comunicada hasta el viernes 18 de diciembre a las 16:00 CET. El PDF se entrega en Blackboard. Preparad 20 diapositivas de 20 s, diez por persona, el QR público de `/info` y la demostración de caos a cargo del profesor.
- **Hitos y sonda externa.** Reunid las pruebas, commits y capturas de los [diez hitos](#diez-hitos-del-profesor). Faltan los informes del profesor del 11 y de las rondas de ciudad con disponibilidad, p99, peor caída, conformidad, integridad y alertas. La sonda externa consulta cada dos segundos. Las muestras del despliegue se obtuvieron desde la VM.
- **Admisión y notificación.** Miguel coordina P06 y P02. Falta un profesional con permiso, un paciente sintético, una clave estable y una referencia de admisión verificada. Para P02 falta acordar transporte protegido y autorización y observar dos envíos con el mismo ID y una única entrega. [Interfaces y acuerdos](INTERFACES.md#mensajes-para-coordinar-las-pruebas)
- **Contrato y plazo crítico.** OpenAPI publica 201 y la ficha pide 202 en degradado. Jorge debe acordar el criterio con el profesor y definir el instante inicial y el acuse operativo de escalado. Bajo contención SQLite se observaron incumplimientos puntuales de cinco segundos desde HTTP. [Mediciones](#candidata-local-del-15-de-diciembre-de-2026)
- **Código común.** Siguen pendientes la cuota agregada de 20 peticiones por segundo por sujeto y la validación obligatoria de la fecha en eventos.

### Mediciones de entrega bajo contención SQLite

El caso histórico de 5,0582 s tenía 2,0785 s desde la primera lectura que vio el alta hasta la primera que vio la marca. Por diferencia, 2,9797 s transcurrieron entre el envío del POST y la observación del alta. El medidor registra ahora ese tramo por separado. Un lector independiente sondea cada 10 ms y mide cuándo son visibles los commits.

| Escenario | Bloqueo de escritura (s) | Máximo desde persistencia (s) | Máximo desde HTTP (s) | Críticos a partir de 5 s desde HTTP |
|---|---:|---:|---:|---:|
| Núcleo, retención 0,65 s | 0,6547 | 3,5339 | 4,3146 | 0/16 |
| Hospital lento, retención 0,65 s | 0,6546 | 3,5098 | 4,3266 | 0/16 |
| Hospital caído, retención 2,45 s, ejecución 1 | 2,4546 | 2,0994 | 5,3969 | 3/16 |
| Hospital caído, retención 2,45 s, ejecución 2 | 2,4533 | 2,0567 | 5,1255 | 1/16 |
| Hospital caído, retención 2,45 s, ejecución 3 | 2,4520 | 2,0705 | 5,4281 | 2/16 |
| Hospital caído, retención 0,65 s | 0,6514 | 2,0537 | 3,2064 | 0/16 |
| Notificaciones caídas, retención 0,65 s | 0,6544 | 2,0565 | 3,2478 | 0/16 |

El peor caso de la tercera ejecución acumuló 3,3688 s hasta observar el alta y 2,0593 s adicionales hasta observar la marca. El bloqueo impide que `BEGIN IMMEDIATE` del alta adquiera el único escritor de SQLite. Tras liberarse el escritor todavía compiten las altas y el trabajo de cola. El ensayo con bloqueo corto redujo el máximo del mismo escenario a 3,2064 s. Mantener cortas las escrituras y copiar con la API de SQLite son medidas bajo control del equipo. Reducir el timeout del alta desplazaría parte de la espera a respuestas reintentables. Adelantar la vigilancia cambiaría el criterio de escalado. La candidata usa un camino de lectura para las claves confirmadas. Las altas nuevas siguen esperando al escritor. Las mediciones comparadas se registran en EVIDENCIAS.md.

```bash
p=app/src/11-Centro-de-emergencias-112/pruebas
python3 -B "$p/medir_escalado.py" --retencion 0.65
python3 -B "$p/medir_escalado.py" --escenario hospital-lento --retencion 0.65
for intento in 1 2 3; do
  python3 -B "$p/medir_escalado.py" --escenario hospital-caido --retencion 2.45
done
python3 -B "$p/medir_escalado.py" --escenario hospital-caido --retencion 0.65
python3 -B "$p/medir_escalado.py" --escenario notificaciones-caidas --retencion 0.65
```

[Concurrencia en WAL](https://www.sqlite.org/wal.html#concurrency)

## Azure · verificación del 429 · 2026-12-17T01:23:38Z

La PR #100 quedó incorporada en `cb3f2f0c8487ffca7852fde2164f38f48697d12f`. El balanceador nginx 1.27.5 ejecuta la configuración 429 de la PR #101, presente en `043f00cf371d91f2bdb5fa07d233fd403002995b`. Huella SHA-256 de la configuración activa `1dbb12dff5910e9376d01c2e9334ac95bf44830b1c4bc12c9302ae45c113f0ed`. Las API, el worker y el vigilante conservan la imagen `7fce239b32a12b0b14b9fdd097899f8bebc2a4bd`, que identifica `/info`. El procedimiento comparó identidad, inicio y reinicios de los cuatro contenedores.

| Comprobación | Resultado |
|---|---|
| Contenedores | Cinco activos, con las dos API saludables. |
| Rutas públicas | HTTP 200 en `/salud/vivo`, `/salud/listo`, `/info` y `/metricas`. |
| 429 local | Configuración activa con la misma huella que la candidata y `nginx -t` correcto. Los 341 rechazos y las 16 sondas HTTP 200 proceden del ensayo local reproducible. |
| SQLite | Copia consistente e íntegra y huella verificada. Integridad, auditoría y conservación de los identificadores anteriores verificados sobre `p08_datos`. |
| Recuperación | Preparada la configuración anterior del balanceador para aplicarla con el volumen activo. |
| Identidad | Emisión y JWKS con HTTP 200 por HTTPS. Firma RS256, vigencia y rol de servicio verificados en memoria. Hospital y Notificaciones desactivados. |

La VM tomó 12 muestras de `/salud/listo` entre `2026-12-17T01:23:32.144Z` y `2026-12-17T01:23:37.897Z`. Hubo 11 respuestas HTTP 200 y un fallo. La pausa de 0,5 s empieza después de cada petición con un timeout de 2 s. El muestreo deja indeterminados los instantes reales del corte.

| Fallos consecutivos | Inicio de la primera sonda fallida | Inicio del siguiente HTTP 200 | Intervalo observado |
|---:|---|---|---:|
| 1 | `2026-12-17T01:23:33.268Z` | `2026-12-17T01:23:33.778Z` | 0,510 s |

La sonda externa de la ciudad y los informes del profesor se registran aparte.

## Azure · preparación de la entrega final · 2026-12-17

La revisión acordada fue `297e6950abfc8fcc0a0b6b0d435c016e533bec5e`. Incorpora la consolidación de evidencias de la PR #110 y la integración del aviso de asignación de la PR #120. GitHub registró las dos PR fusionadas y dos checks `pruebas` correctos en cada una. Tras actualizar referencias, `origin/main` estaba en `c412af719b1acddc0262c6c4129b1a026c44ce60`. Se conservó el SHA acordado como candidata. [PR #110](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/110) · [PR #120](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/120)

| Comprobación | Resultado |
|---|---|
| Pruebas sobre `297e695` | 448 generales y 167 de P08 superadas con Python 3.12.16. En ambas ejecuciones apareció la advertencia de Starlette TestClient. |
| Compose de la candidata | Configuración validada con entorno sintético. API, worker y vigilante resuelven la etiqueta con el SHA completo. |
| Ensayo local de restauración | SQLite sintética íntegra, tres incidentes recuperados, replay HTTP 201 y reenvío del outbox con el mismo ID. |
| Huella de nginx en la candidata | `1dbb12dff5910e9376d01c2e9334ac95bf44830b1c4bc12c9302ae45c113f0ed`, igual a la observada en Azure a las 01:23 UTC. La lectura actual de la configuración activa quedó pendiente. |
| Revisión efectiva antes del despliegue | `7fce239b32a12b0b14b9fdd097899f8bebc2a4bd` en `/info` y en la etiqueta OCI de las dos API, el worker y el vigilante. ID de imagen `sha256:fc8f9729be94ab70f20eb22f351e2bddd9f5a99b7f3eac864b1efc008d4a0c34`. El checkout remoto apuntaba a `169a4e9ee5c84f2814a6a2dc85281fd53d693039`. |
| Estado inicial hacia las 22:26 UTC | API 1 y API 2 saludables, nginx `1.27.5-alpine`, worker y vigilante activos. Las dos réplicas devolvieron HTTP 200 directamente en vivo y listo. |
| HTTP por nginx | `/salud/vivo`, `/salud/listo`, `/info` y `/metricas` devolvieron HTTP 200. Las métricas devolvieron cero errores 5xx. |
| SQLite activa | Ambas API leyeron `p08_datos` en WAL. Incidentes, cola y outbox tenían cero filas en los recuentos consultados. La copia de producción, la verificación de integridad y el contraste de persistencia quedaron pendientes. |
| Integraciones | Identidad configurada por HTTPS, autenticación real pendiente en esta intervención. Hospital y Notificaciones tenían sus URL efectivas vacías en las dos API, worker y vigilante. |
| Intervención inicial | Diagnóstico de solo lectura y preparación de los procedimientos de copia y rollback. |

El estado inicial se capturó mediante SSH de solo lectura. El operador hizo las copias y las intervenciones posteriores desde su Terminal. Los registros saneados de SSH, GitHub, pytest y del ensayo de restauración se conservaron localmente.

## Azure · primer intento y rollback · 2026-12-17

El primer intento sustituyó las réplicas y los procesos de P08. El control de logs activó el rollback al clasificar como crítico un error de nginx al leer una cabecera upstream. El operador registró `ROLLBACK_VERIFICADO`. Los eventos de Docker sitúan el arranque de las réplicas recuperadas y de los procesos anteriores entre **22:51:12 y 22:51:31 UTC**. El diagnóstico posterior confirmó `7fce239b32a12b0b14b9fdd097899f8bebc2a4bd`, las dos API saludables, los cinco contenedores activos y HTTP 200 en los cuatro endpoints. El operador verificó la integridad de SQLite y registró **44 sondas sin rachas de fallo** durante el intento y la recuperación.

| Señal en nginx | Estados upstream | Peers distintos | HTTP final |
|---|---|---:|---:|
| Conexión rechazada | `502, 200` | 2 | 200 |
| Tiempo de espera de conexión | `504, 200` | 2 | 200 |
| Error al leer la cabecera upstream | `502, 200` | 2 | 200 |

El recolector del operador relacionó las tres señales con peticiones recuperadas por otro upstream. Las dos API, el worker y el vigilante registraron cero errores críticos y cero HTTP 5xx. Nginx registró cero 5xx finales. El fallo al leer la cabecera fue real en el primer upstream y el rollback fue un falso positivo del clasificador. Con la corrección, la misma ventana produjo cero errores críticos.

El clasificador operativo solo registra como recuperado un error de cabecera si una única lectura GET o HEAD coincide por método, ruta, intervalo y upstream fallido, y el acceso demuestra un 502/504 de ese upstream seguido de HTTP 200 de otro peer. Los 5xx finales, los críticos sin recuperación demostrada y las coincidencias ambiguas siguen activando el rollback. El operador reprodujo con nginx 1.27.5 Alpine en Docker un `502, 200` entre dos réplicas y comprobó los controles negativos HTTP 502 y 503. Una prueba local del flujo verificó que los 5xx disparan el rollback. El ajuste se aplicó al lanzador de la operación. La revisión de la aplicación y la configuración de nginx conservaron el SHA acordado.

## Azure · despliegue final de 297e695 · 2026-12-18 CET

Los eventos de Docker registraron el arranque de `p08-api-7` a las **23:15:28 UTC** del 17 de diciembre (**00:15:28 CET** del 18), de `p08-api-8` a las **23:15:36 UTC** y del worker y el vigilante a las **23:15:46 UTC**. Se mantuvo activo el contenedor de nginx durante la sustitución. El operador confirmó `DESPLIEGUE_VERIFICADO` y el diagnóstico independiente por SSH de solo lectura confirmó el estado final.

| Comprobación | Resultado |
|---|---|
| Revisión efectiva | `297e6950abfc8fcc0a0b6b0d435c016e533bec5e` en `/info` y en la etiqueta OCI de ambas API, worker y vigilante. ID de imagen `sha256:4a1fbd9953d0f07dde46b9fdb5440b66c4993e48bdfe4f22d207d88cf15fb2b8`. |
| Contenedores | `p08-api-7` y `p08-api-8` saludables. `p08-lb-1`, `p08-worker-p08-1` y `p08-vigilante-p08-1` activos. Cero reinicios en las dos API, el worker y el vigilante en el diagnóstico posterior. |
| Endpoints | HTTP 200 por nginx en `/salud/vivo`, `/salud/listo`, `/info` y `/metricas`. Vivo y listo también devolvieron HTTP 200 directamente en ambas API. |
| SQLite y respaldo | El verificador exigió una nueva copia consistente, su SHA-256, integridad, claves foráneas, restauración de prueba y contraste con el archivo compartido por ambas API. Tras el cambio, el operador confirmó la integridad. El diagnóstico por SSH observó `p08_datos` montado en `/data`, SQLite en WAL y cero incidentes y filas de outbox. |
| P01 Identidad | El operador verificó emisión por HTTPS, firma RS256 y rol `servicio`. |
| Hospital y Notificaciones | Desactivados. El diagnóstico confirmó ambas URL vacías en las dos API, el worker y el vigilante. |
| nginx y 429 | El verificador cotejó la configuración activa con SHA-256 `1dbb12dff5910e9376d01c2e9334ac95bf44830b1c4bc12c9302ae45c113f0ed`. |
| Logs e interrupción | El operador registró cero errores críticos, cero HTTP 5xx y **23 sondas sin rachas de fallo**. El muestreo no detectó interrupción. Los 18 s entre el primer y el último arranque registrado delimitan la sustitución de procesos. |

El respaldo SQLite, sus huellas, la configuración privada de rollback y los registros originales se conservan en el directorio privado de cada ejecución de Azure. El intento anterior conserva `recuperacion.json`, `logs-despliegue.json` y `muestras.json`. El intento final conserva `copia-verificada.json`, `revision-copia-produccion.json`, `verificacion.json`, `senales-despliegue.json` y `muestras.json`. El diagnóstico SSH y los eventos de Docker se guardaron localmente en forma saneada. La copia de producción, el entorno privado y los registros crudos permanecen en la VM.
