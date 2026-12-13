# Interfaces del P08 para Miguel Tort

## Reparto e integración

La rama conjunta arranca el panel mediante `web:app` y los dos procesos de fondo mediante `operacion`. El procedimiento y los acuerdos todavía pendientes están en [DESPLIEGUE.md](DESPLIEGUE.md) y [EVIDENCIAS.md](EVIDENCIAS.md#fase-3--integración-conjunta).

Jorge mantiene `modelos.py`, `repositorio.py`, `cola.py`, el alta, la consulta y la auditoría en `dominio.py`, y las pruebas de estas piezas. Miguel puede desarrollar sus adaptadores de Hospital y Notificaciones, worker, panel y observabilidad en módulos propios de esta carpeta. El panel puede declarar su propio `APIRouter`; coordinad una única edición de `dominio.py` para registrarlo cuando esté listo. El worker importa `.cola` y los adaptadores. La cola usa SQLite común y queda libre de imports hacia el worker, el panel y los adaptadores.

El cargador importa `equipo.dominio` y expone `ESQUEMA`, `DEPENDENCIAS`, `router`, `auditoria` y `al_recibir_evento`. La lista de dependencias contiene `hospital`, `notificaciones` e `identidad`. El hook de entrada carece de efectos de negocio porque P08 consume cero tipos de evento. `origin/main` ya incluye el cargador. El arnés `tests/test_e11_fixtures.py`, importado solo por las suites del P08, permite probar la API de P08 con el código común y SQLite temporal, incluso desde una revisión anterior al cargador.

## Cola y worker de asignación

Las funciones de `cola.py` usan la base configurada en `app.comun.db`. Cada escritura abre y termina su propia transacción antes de devolver el resultado. Los instantes son segundos Unix UTC y las duraciones se expresan en segundos.

| Función | Retorno y efecto |
| --- | --- |
| `reservar(*, duracion_s=3.0)` | `Reserva` con el siguiente incidente disponible, o `None`. Ordena por gravedad descendente y antigüedad ascendente. En empates de tiempo usa el orden de inserción. Incrementa `intento` y devuelve un token nuevo, también al recuperar una reserva vencida. |
| `reprogramar(reserva, *, demora_s)` | `True` si la reserva seguía vigente y el próximo intento quedó aplazado. `False` si la reserva había vencido o cambiado. El incidente sigue en `recibido`. La demora debe ser finita y no negativa. |
| `confirmar_asignacion(reserva, *, persistir_local=None)` | `True` si la reserva seguía vigente y el incidente quedó `asignado`. `False` si el intento está obsoleto. `persistir_local(c, reserva)` es una escritura opcional en la misma transacción, por ejemplo `eventos.publicar` con la conexión `c`. Una excepción revierte la asignación y esas escrituras. La función debe limitarse a SQLite y trabajo local breve. |
| `escalar_criticos(*, anticipacion_s=2.0, limite=100)` | Lista de IDs marcados en esa transacción, sin orden de retorno garantizado. Busca hasta `limite` críticos pendientes por primeros vencimientos, incluidos los que tienen reserva o demora de reintento. Los plazos ya vencidos siguen siendo elegibles. La marca se escribe una vez. |

`Reserva` es inmutable y contiene `incidente_id`, `dueno` (el `sub` del creador), `ubicacion`, `descripcion`, `gravedad`, `creado`, `intento` (empieza en 1), `token` y `vence_en`. La duración se cuenta desde la toma efectiva del incidente tras seleccionarlo. `BEGIN IMMEDIATE` serializa la selección y la escritura entre procesos que comparten SQLite. Al vencer el plazo, otra réplica puede reservar el incidente. El token y el vencimiento impiden que el intento anterior confirme o reprograme el trabajo de la nueva réplica.

`reservar` y `escalar_criticos` primero sondean en lectura. Si hay trabajo, vuelven a seleccionarlo bajo `BEGIN IMMEDIATE`. Sus conexiones usan un `busy_timeout` de 50 ms por intento de bloqueo. Ante `sqlite3.OperationalError` con código `SQLITE_BUSY` o `SQLITE_LOCKED`, volved a intentar en el siguiente ciclo y registrad la contención. `None` y `[]` siguen indicando un sondeo sin trabajo elegible. `reprogramar` y `confirmar_asignacion` conservan la transacción común.

El worker de Miguel toma una reserva, ejecuta las llamadas a Hospital fuera de SQLite y confirma el resultado con una escritura local. Tras un fallo recuperable, llama a `reprogramar` con una demora acotada. Si el proceso cae antes de reprogramar, la reserva sigue recuperable al vencer. Si la confirmación devuelve `False`, el worker deja el incidente a la réplica con reserva vigente. Dimensionad la reserva para cubrir el tiempo de autenticación, las consultas, la admisión y la confirmación. El tiempo total de red debe estar acotado y ajustado con pruebas.

Para Hospital, la consulta de camas es `GET /v1/camas`. El contrato de `POST /v1/ingresos` exige un paciente, un motivo, una clave de idempotencia y rol `profesional`. Hay que acordar con P06 qué credencial autorizada usará P08 y cómo se obtiene el identificador de paciente. `Reserva.dueno` identifica al creador del aviso. Para una admisión acordada, conservad una clave estable por incidente para el mismo cuerpo, incluso tras vencer la reserva o reiniciar el worker. La reserva protege el estado local. La idempotencia de P06 debe proteger la admisión externa si se pierde su respuesta.

## Plazo para gravedad 5 y modo degradado

La ficha pide asignar o escalar en menos de 5 s. Al crear un incidente de gravedad 5, SQLite registra el vencimiento `creado + 5.0` en la misma transacción que el alta. Un vigilante independiente de las llamadas a Hospital debe consultar `escalar_criticos()` periódicamente. Con el valor inicial de `anticipacion_s=2.0`, los críticos se pueden marcar al cumplir 3 s. Ese margen permite absorber la cadencia del vigilante y la latencia local antes del vencimiento. Como configuración de partida para las pruebas, ejecutad el vigilante cada 100 ms y procesad lotes adicionales si el anterior sale lleno. Ajustad el tamaño y la cadencia con carga representativa. Un fallo de Hospital conserva el incidente y los reintentos, y el alta sigue pudiendo admitir otras emergencias válidas mientras SQLite e Identidad permiten atenderlas.

`escalado_en` es un marcador duradero de que un crítico requiere atención. Se conserva aunque el incidente se asigne después y se puede consultar desde otro proceso tras un reinicio. El estado público sigue siendo `recibido` hasta una asignación o un cambio de estado previsto en el contrato. La ficha no define quién debe actuar ante un escalado, qué acción se exige ni qué acuse acredita su cumplimiento. El OpenAPI enumera `recibido`, `asignado`, `en_camino` y `cerrado`, y carece de un estado `escalado` y de un endpoint de escalado. Acordad con el profesor si el registro local basta, qué acción operativa corresponde y desde qué instante se mide el plazo externo.

La ficha describe `202` cuando Hospital no responde. El OpenAPI del `POST /v1/incidentes` solo publica `201` como respuesta de éxito. Esta fase devuelve `201 {id, estado: recibido}` al persistir el alta. El estado de Hospital se determina después. Un reenvío idempotente reproduce el código y cuerpo originales. Queda pendiente acordar con el profesor si se incorpora `202` y en qué condición observable se elige.

Las pruebas con reloj simulado verifican el umbral y la recuperación durante un fallo de Hospital. La medición local con reloj real y dos procesos está en `EVIDENCIAS.md`. Una escritura suficientemente larga puede impedir el escalado local dentro del plazo porque SQLite admite un solo escritor. Una reserva vigente impide que otra réplica tome el mismo incidente. El vigilante puede escalarlo antes de que venza la reserva, siempre que pueda escribir. Para acreditar el plazo operativo, medid desde la recepción HTTP hasta el registro de asignación o de escalado aceptado, con dos réplicas y el vigilante activo. Incluid saturación de avisos leves, ráfagas críticas, Hospital lento o caído, reinicios y contención de SQLite. Verificad el plazo individual de cada incidente crítico.

## Esquema SQLite, panel y observabilidad

| Tabla o elemento | Columnas y uso |
| --- | --- |
| `incidentes` | `id` clave primaria, `dueno`, `ubicacion`, `descripcion`, `gravedad` entera entre 1 y 5, `estado` del contrato, `creado`, `asignado_en` nulo hasta confirmar. |
| `incidentes_pendientes_prioridad` | Índice parcial por `gravedad DESC, creado ASC` para filas en `recibido`. |
| `cola_incidentes` | Una fila por incidente encolado. `incidente_id` clave primaria, `disponible_en`, `intentos`, `token_reserva`, `reserva_hasta`, `vence_critico_en` para el vigilante y `escalado_en` para el registro local. `vence_critico_en` se limpia al confirmar o marcar el escalado. Los intentos y el escalado quedan disponibles para consulta. |
| `cola_incidentes_criticos` | Índice parcial de vencimientos críticos activos. El trigger `incidentes_encolar_al_crear` encola las altas dentro de la transacción y el esquema incorpora `recibido` anteriores al arrancar. Reaplicar `ESQUEMA` conserva reservas, demoras e intentos. |
| `idempotencia`, `outbox`, `eventos_recibidos` | Tablas de la plantilla. El alta persiste su clave de idempotencia con el incidente y la entrada de cola. La confirmación admite escritura local de outbox. |

El panel de inspector puede consultar `incidentes` con `db.lectura()`. Para abiertos, agrupa por `gravedad` las filas cuyo `estado` difiere de `cerrado`. El tiempo medio en segundos se calcula con `AVG(asignado_en - creado)` sobre filas con `asignado_en` presente. La auditoría existente usa una única consulta. `recibidos` es el total acumulado, `asignados` incluye `asignado` y `en_camino`, `pendientes` incluye todo `recibido` y `cerrados` cuenta `cerrado`. Una reserva, demora o marca de escalado conserva el incidente en pendientes mientras siga `recibido`.

Para observabilidad, registrad duración y resultado de intentos, expiraciones de reservas, fallos de SQLite y tiempos de asignación o escalado. Para comprobar el objetivo desde la persistencia, comparad el primer instante disponible entre `asignado_en` y `escalado_en` con `creado`; para la medición externa, añadid el tiempo previo al alta. La consulta de escalados aún pendientes combina `estado = 'recibido'` con `escalado_en IS NOT NULL`. Las métricas comunes ya exponen RED y outbox. Limitad los registros al ID del incidente, gravedad, tiempos y resultado de operación.

## Propuesta para P02 Notificaciones

Pendiente de confirmación por el equipo de P02. El destinatario del aviso es quien registró el incidente. Cuando Hospital confirme la asignación, el worker de Miguel puede construir `datos` en `persistir_local(c, reserva)` y usar `eventos.publicar(c, "notificaciones", "incidente.asignado", datos)`. La función común genera `id` y `fecha` y toma `origen` de `SERVICIO`. Configurad `SERVICIO=emergencias` para P08.

```json
{
  "id": "identificador-unico-del-evento",
  "tipo": "incidente.asignado",
  "origen": "emergencias",
  "fecha": "2026-01-01T10:00:00+00:00",
  "datos": {
    "incidente_id": "incidente-sintetico",
    "llamante": "sub-sintetico-del-creador",
    "gravedad": 5,
    "prioridad": "alta"
  }
}
```

`id` identifica de forma única el evento, `fecha` usa UTC en ISO 8601 y `datos.llamante` es el `sub` del token de quien hizo el alta. Acordad con P02 cómo resuelve ese `sub` a un destinatario de aviso. La vía principal de asignación es `/v1/eventos` con outbox y reintentos. Reservad las llamadas directas de prioridad `alta` para avisos distintos, evitando duplicar el aviso de asignación. La confirmación de asignación, la persistencia del evento y el identificador de outbox quedan unidos en la transacción cuando Miguel conecte el callback.

## Despliegue

En una revisión que incluya el cargador y P08, usad `DOMINIO_CARPETA=11-Centro-de-emergencias-112`, `SERVICIO=emergencias` y `PAREJA=P08`. Las réplicas web, el worker y el vigilante deben montar la misma `DB_RUTA` persistente en la misma máquina. Conservad las escrituras locales breves y dejad que el servicio común gestione el envío del outbox. El worker puede ejecutarse como proceso aparte después de cargar `app.dominio` y registrar `equipo`, o usar un punto de arranque acordado con el responsable del código común. Inicializad el esquema antes de reservar. La configuración de URLs y credenciales corresponde al entorno de despliegue de Miguel.
