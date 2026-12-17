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
| `escalar_criticos(*, anticipacion_s=2.0, anticipacion_reintento_s=None, limite=100)` | Lista de IDs marcados en esa transacción, sin orden de retorno garantizado. Busca hasta `limite` críticos pendientes por primeros vencimientos, incluidos los que tienen reserva o demora de reintento. La anticipación adicional aplica a incidentes ya reprogramados. Los plazos ya vencidos siguen siendo elegibles. La marca se escribe una vez. |

`Reserva` es inmutable y contiene `incidente_id`, `dueno` (el `sub` del creador), `ubicacion`, `descripcion`, `gravedad`, `creado`, `intento` (empieza en 1), `token` y `vence_en`. La duración se cuenta desde la toma efectiva del incidente tras seleccionarlo. `BEGIN IMMEDIATE` serializa la selección y la escritura entre procesos que comparten SQLite. Al vencer el plazo, otra réplica puede reservar el incidente. El token y el vencimiento impiden que el intento anterior confirme o reprograme el trabajo de la nueva réplica.

`reservar` y `escalar_criticos` primero sondean en lectura. Si hay trabajo, vuelven a seleccionarlo bajo `BEGIN IMMEDIATE`. Sus conexiones usan un `busy_timeout` de 50 ms por intento de bloqueo. Ante `sqlite3.OperationalError` con código `SQLITE_BUSY` o `SQLITE_LOCKED`, volved a intentar en el siguiente ciclo y registrad la contención. `None` y `[]` siguen indicando un sondeo sin trabajo elegible. `reprogramar` y `confirmar_asignacion` conservan la transacción común.

El worker de Miguel toma una reserva, ejecuta las llamadas a Hospital fuera de SQLite y confirma el resultado con una escritura local. Tras un fallo recuperable, llama a `reprogramar` con una demora acotada. Si el proceso cae antes de reprogramar, la reserva sigue recuperable al vencer. Si la confirmación devuelve `False`, el worker deja el incidente a la réplica con reserva vigente. Dimensionad la reserva para cubrir el tiempo de autenticación, las consultas, la admisión y la confirmación. El tiempo total de red debe estar acotado y ajustado con pruebas.

Para Hospital, la consulta de camas es `GET /v1/camas`. El contrato de `POST /v1/ingresos` exige un paciente, un motivo, una clave de idempotencia y rol `profesional`. Hay que acordar con P06 qué credencial autorizada usará P08 y cómo se obtiene el identificador de paciente. `Reserva.dueno` identifica al creador del aviso. Para una admisión acordada, conservad una clave estable por incidente para el mismo cuerpo, incluso tras vencer la reserva o reiniciar el worker. La reserva protege el estado local. La idempotencia de P06 debe proteger la admisión externa si se pierde su respuesta.

## Plazo para gravedad 5 y modo degradado

La ficha pide asignar o escalar en menos de 5 s. SQLite registra `creado + 5.0` al dar de alta un crítico. El vigilante independiente de Hospital usa `anticipacion_s=2.0` y `anticipacion_reintento_s=3.0`, que permiten marcar un crítico pendiente desde los 3 s de edad o desde los 2 s si ya fue reprogramado. Sondea cada 100 ms y procesa otro lote de inmediato si el anterior se llena. Un fallo de Hospital conserva el incidente y sus reintentos. El alta sigue admitiendo otras emergencias mientras SQLite e Identidad estén disponibles.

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

## Acuerdo con P02 Notificaciones

Jorge propuso el contrato el 11 de diciembre a las 14:46 y Manuel lo aceptó a las 14:54. Manuel confirmó que el receptor está implementado y probado. Tras confirmar una asignación, el worker guarda el aviso mediante `eventos.publicar(c, "notificaciones", "incidente.asignado", datos)` dentro de la misma transacción. El helper genera `id` y `fecha`, y toma `origen` de `SERVICIO=emergencias`.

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

`fecha` es obligatoria y P08 la serializa en UTC en ISO 8601. P02 usa `datos.llamante`, el `sub` del token del creador del incidente, como destinatario. `datos.incidente_id` identifica el incidente. `datos.gravedad` conserva el entero de 1 a 5 registrado en el alta. `datos.prioridad` vale siempre `alta`, con independencia de la gravedad. El outbox envía el sobre mediante `POST /v1/eventos` con `Authorization: Bearer` y un token de servicio emitido por P01. Conserva el cuerpo y el ID del evento en los reintentos y usa ese mismo ID en `Idempotency-Key`.

P02 confirma HTTP 200 con `estado: procesado` para un evento nuevo y HTTP 200 con `estado: repetido` para un ID duplicado, con una sola entrega. Devuelve HTTP 400 para una petición incorrecta y HTTP 401 ante un error de autenticación. El outbox de P08 marca como enviado con cualquier 2xx, sin comprobar `estado`. Con 400, 401 o 3xx conserva el evento pendiente y reintenta. El cliente invalida el token en caché al recibir 401.

P02 confirma que su endpoint es `http://16.16.148.126/v1/eventos`. P02 autoriza coordinar con `usuario-1` o `usuario-2` la comprobación por ID de evento en el buzón. P01 ya emitió un token válido. Falta que P02 confirme canal, aceptación del servicio y autorización del ensayo. El procedimiento para un ensayo protegido y sus criterios de aceptación están en [DESPLIEGUE.md](DESPLIEGUE.md#prueba-conjunta-de-notificaciones).

Para este aviso se usa únicamente el outbox. Si se usa `POST /v1/notificaciones` para otro aviso, se conserva su `Idempotency-Key` durante los reintentos. El ciudadano consulta su buzón con su propio token mediante `GET /v1/buzon/{usuario}`. Hacienda confirmó el 12 de diciembre a las 20:24 la llegada de un evento propio a un buzón.

## Transporte de salida de P08

Hospital y Notificaciones usan la URL base de su propia entrada en `ciudad.json` (`http://158.220.83.35` y `http://16.16.148.126`, respectivamente). Se conserva la autoridad publicada, incluido su puerto explícito. Una entrada HTTP admite HTTP o HTTPS. Una entrada HTTPS exige HTTPS. El worker aplica esa regla a `GET /v1/camas` y el outbox a `POST /v1/eventos` antes de pedir o reutilizar un token. Una variable de URL vacía deshabilita la dependencia.

HTTP se admite por excepción en el entorno académico y deja sin cifrar los tokens Bearer y los cuerpos de las peticiones. La URL de Identidad debe usar HTTPS con el host y puerto que publica el catálogo, también si se define `IDENTIDAD_URL`. El cliente de salida de P08 aplica esa regla a `POST /v1/tokens` antes de usar la caché y a `GET /.well-known/jwks.json` antes de consultar las claves. Las peticiones HTTPS verifican el certificado y el nombre del servidor. El transporte de P08 ignora los proxies heredados y deja las redirecciones sin seguir.

El verificador de P08 comprueba la firma RS256 y las declaraciones obligatorias `exp` y `sub`. La caché dura 600 s y un `kid` desconocido fuerza una consulta para admitir claves nuevas. Si falla el refresco, el verificador conserva las claves conocidas y reduce el plazo de su caché a 30 s. `web:app` aplica este verificador también a auditoría y eventos mediante una dependencia de FastAPI de esa aplicación.

## Coordinación con P01 y P06

- **P01 Identidad.** Diego confirmó el despliegue en `https://identidad.diegomartinezh.es`, `POST /v1/tokens` con `usuario` y `clave`, y la cuenta solicitada `servicio-emergencias` con rol `servicio` y claim `servicio: emergencias`. `iat` y `exp` usan tiempo UNIX. Los tokens duran unos 15 minutos y las claves anteriores permanecen en JWKS durante 15 minutos tras una rotación. El cliente de P08 renueva en los últimos 60 s e invalida el token tras un 401. El verificador refresca JWKS al encontrar un `kid` nuevo. El registro de Azure del 16/12 confirma emisión y validación. La rotación se ensayó en local.
- **P06 Hospital.** El `GET /v1/camas` publicado devuelve `{"libres_por_planta":{"1":2}}` y admite roles `servicio` e `inspector`. P08 lee ese mapa. Ver camas libres mantiene el incidente en `recibido`; para confirmar una asignación hace falta una admisión autorizada y una referencia de Hospital.
- **Evento para Hospital.** El worker actual solo encola a Notificaciones. El helper admite un destino Hospital explícito, que el flujo de producción aún no usa. El OpenAPI P06 declara que consume `incidente.asignado`; `POST /v1/eventos` deduplica por ID, pero el handler de Hospital en la referencia local de `main` lanza `NotImplementedError` para ese tipo. La transacción de recepción se revierte, así que el emisor puede reintentar. Andrea pidió esperar a concretar los datos. Kevin mantiene el handler y debe confirmar el efecto esperado y el acuse. La propuesta `incidente_id`, `llamante`, `gravedad`, `prioridad` identifica el incidente y al creador del aviso. Para una admisión falta identificar al paciente de forma autorizada e independiente del llamante.
- **Admisión e idempotencia.** `POST /v1/ingresos` exige rol `profesional`, paciente, motivo e `Idempotency-Key`. Acordad qué actor está autorizado y qué referencia indica éxito. Reutilizad una clave estable por incidente y cuerpo entre reservas y reinicios. P06 debe deduplicar la admisión y asignar la cama en su propia transacción. Acordad cuál es el actor que admite al paciente para evitar que una recepción de evento repita una admisión ya efectuada.

### Propuesta para Kevin, pendiente de acuerdo

El ejemplo comunicado llevaba además `llamante: "ciudadano-001"`. Ese valor identifica a quien avisó y sigue siendo el destinatario acordado con P02. Para P06, proponemos el siguiente `datos` dentro del sobre común con `id`, `tipo: incidente.asignado`, `origen: emergencias` y `fecha`. El nombre del campo de correlación queda por confirmar.

```json
{
  "incidente_id": "inc-001",
  "gravedad": 5,
  "prioridad": "alta",
  "ingreso_id": "ingreso-001"
}
```

1. Antes de solicitar un ingreso, un actor autorizado identifica al paciente mediante un canal acordado con P06. El contrato de alta del 112 carece de identificador de paciente. P06 debe confirmar si el ingreso lo inicia su propio profesional o un actor con autorización profesional explícita. El token de servicio actual de P08 no concede ese permiso.
2. El actor acordado solicita un único ingreso con `paciente`, `motivo` e `Idempotency-Key` estable por incidente y cuerpo. Si se pierde el acuse, conserva la clave y recupera el mismo resultado. Pedimos que P06 deduplique la solicitud y asigne la cama en su propia transacción.
3. P08 confirma `asignado` solo al recibir una confirmación verificable de Hospital con la referencia del ingreso. Acordad el canal para recibirla si el profesional de Hospital inicia el ingreso. Un GET de camas no confirma el ingreso.
4. Después de confirmar, si P06 necesita consumir `incidente.asignado`, P08 lo encola como aviso de correlación. Hospital valida el origen y deduplica por el ID estable del evento en la misma transacción que registra o correlaciona el aviso. Responde con éxito tras confirmar el registro, también al recibir el mismo ID otra vez. El aviso posterior no abre otro ingreso ni asigna otra cama.

Esta secuencia evita que P06 espere `incidente.asignado` para crear el mismo ingreso que P08 necesita confirmar antes de publicar el evento. Si se necesita una solicitud previa por evento, habrá que acordar otro mensaje y su autorización. La propuesta queda pendiente de confirmación con Kevin y el profesor.

## Despliegue

En una revisión que incluya el cargador y P08, usad `DOMINIO_CARPETA=11-Centro-de-emergencias-112`, `SERVICIO=emergencias` y `PAREJA=P08`. Las réplicas web, el worker y el vigilante deben montar la misma `DB_RUTA` persistente en la misma máquina. Usad ambos Compose de P08. Cada proceso de la API inicia el emisor propio en el ciclo de vida de `web:app`. El worker y el vigilante arrancan con `operacion` e inicializan el mismo esquema antes de procesar trabajo. El arranque directo de la plantilla usaría el emisor común y perdería el filtro de destinos de P08.

## Mensajes para coordinar las pruebas

Estado leído en `7fce239`. El directorio 02 de main carece de implementación verificable. El contrato de P02 y la confirmación de Manuel son las fuentes sobre el receptor. Para P06, `5bfcd90` aporta pacientes y `c96e782` camas. En ese árbol la ruta de ingresos sigue ausente y el handler del aviso está pendiente. Verificar con los equipos qué versión sirven. Las bases publicadas para ambos son HTTP. Mantener los destinos desactivados hasta confirmar canal protegido, coordinación y revisión de pendientes del outbox.

**Para Manuel · P02**

> Somos Jorge y Miguel, P08. Ya validamos en Azure el token de servicio emitido por P01. ¿Qué canal protegido admite vuestra versión de POST /v1/eventos y qué horario os conviene? Proponemos acordar el sub exacto de usuario-1 o usuario-2 y enviar dos veces el mismo incidente.asignado sintético con igual ID, fecha, cuerpo y clave. ¿Podéis confirmar que aceptáis servicio-emergencias y que el titular verá una sola entrega de prioridad alta? Nos bastan el ID de prueba, las horas, los dos acuses y el recuento en el buzón.

**Para Andrea y Kevin · P06 Hospital**

> Somos Jorge y Miguel, P08. Podemos consultar libres_por_planta en el simulador. ¿Qué revisión tenéis desplegada, por qué canal protegido y cuándo podemos probar GET /v1/camas? Para la admisión proponemos que vuestro profesional tramite un paciente de prueba autorizado. ¿Podéis confirmar cómo relacionar incidente_id con ingreso_id y cómo recuperar la misma referencia si se pierde el acuse? Nuestra cuenta de servicio carece de rol profesional. Queremos acordar también si necesitáis incidente.asignado después del ingreso y qué efecto deduplicáis.

**Criterios y secuencia**. En P02 confirmar con el titular el recuento inicial por ID nuevo y luego los dos acuses y el incremento de uno. Conservar evidencia sintética sin cabeceras Bearer. Si se desconoce el resultado del primer intento, consultar el efecto antes de repetir. La fecha y el ID del sobre se generan una sola vez. En P06, si el paciente de prueba no existe, el servicio autorizado lo registra con `POST /v1/pacientes`, id, nombre, poliza y clave propia. Acordar para el profesional una clave de ingreso estable como `p08-ingreso-<incidente_id>`. Guardar la intención antes de salir y conciliar la misma referencia tras reinicio. Esperar 201 y referencia de ingreso verificable o 409 por falta de camas. Hay que implementar el adaptador y persistir la correlación. Mantener separado el ID del aviso posterior.

**Para el profesor**

> El OpenAPI publica 201 por crear el incidente. La ficha pide 202 si Hospital falla y el worker consulta después de responder. ¿Qué señal y código se evaluarán? Para críticos, ¿desde qué instante se miden los cinco segundos y qué acción y acuse acreditan la escalada? ¿Podemos recuperar el informe del 11 y las muestras de la ventana para documentar la sonda y confirmar quién coordina pe3-final en el repositorio compartido?

### Estado comprobado en el repositorio el 17 de diciembre

La consulta de camas y el registro de pacientes de P06 constan en `cb3f2f0`. La admisión y el receptor de `incidente.asignado` siguen pendientes en esa revisión. La carpeta P02 de `main` conserva el marcador de plantilla. El acuerdo registrado con Manuel sigue siendo la referencia disponible para el receptor. Faltan una referencia real de ingreso y una prueba coordinada de entrega única con credenciales autorizadas y transporte protegido. Miguel está coordinando ambas integraciones.
