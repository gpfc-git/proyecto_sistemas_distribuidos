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

El worker de Miguel toma una reserva, ejecuta las llamadas a Hospital fuera de SQLite y confirma el resultado con una escritura local. Tras un fallo recuperable, llama a `reprogramar` con una demora acotada. Si el proceso cae antes de reprogramar, la reserva sigue recuperable al vencer. Si la confirmación devuelve `False`, el worker deja el incidente a la réplica con reserva vigente. Dimensionad la reserva para cubrir la autenticación, la consulta y la confirmación local. El tiempo total de red debe estar acotado y ajustado con pruebas.

La consulta de camas y el aviso posterior a la asignación siguen el [acuerdo actualizado con P06 Hospital](#acuerdo-actualizado-con-p06-hospital).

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

## Coordinación con P01

- **P01 Identidad.** Diego confirmó el despliegue en `https://identidad.diegomartinezh.es`, `POST /v1/tokens` con `usuario` y `clave`, y la cuenta solicitada `servicio-emergencias` con rol `servicio` y claim `servicio: emergencias`. `iat` y `exp` usan tiempo UNIX. Los tokens duran unos 15 minutos y las claves anteriores permanecen en JWKS durante 15 minutos tras una rotación. El cliente de P08 renueva en los últimos 60 s e invalida el token tras un 401. El verificador refresca JWKS al encontrar un `kid` nuevo. El registro de Azure del 16/12 confirma emisión y validación. La rotación se ensayó en local.

## Acuerdo actualizado con P06 Hospital

La confirmación de Andrea y Kevin sustituye el acuerdo anterior. P08 consulta `GET /v1/camas` con su token de servicio. El código publicado en `main` admite `servicio` e `inspector` y devuelve HTTP 200 con un mapa `libres_por_planta`, por ejemplo `{"libres_por_planta":{"1":2}}`. P08 valida cantidades enteras no negativas. La disponibilidad deja el incidente en `recibido` y el worker conserva sus reintentos hasta que haya una confirmación de asignación. Si Hospital falla, el incidente sigue en la cola y el vigilante conserva el escalado local.

Hospital propone tramitar directamente los ingresos con su personal. Su `POST /v1/ingresos` requiere rol `profesional`, recibe `{paciente, motivo}`, exige `Idempotency-Key` y responde HTTP 201 con `{id, paciente, id_cama, planta, estado, cobertura, creado}`. `paciente` es el `sub` de Identidad de un paciente previamente registrado. P08 conserva su rol de servicio y solo usa el `sub` de quien llamó para el aviso. La consulta de camas y el aviso dejan los ingresos y la ocupación de camas a cargo de Hospital.

Hospital acepta `incidente.asignado` con `incidente_id`, `llamante`, `gravedad` y `prioridad` dentro de `datos`, según el mismo sobre mostrado en el [acuerdo con P02](#acuerdo-con-p02-notificaciones). `llamante` es el `sub` de quien creó el aviso, `gravedad` es un entero de 1 a 5 y `prioridad` vale `alta`. Hospital registra el aviso por ID de evento, sin efectos sobre ingresos o camas. No se envían el motivo, un identificador de paciente ni un campo de ingreso.

### Emisión y recepción del aviso P06

- Una confirmación válida del worker encola el aviso de Notificaciones y, con `P08_AVISOS_HOSPITAL=1`, el de Hospital en la misma transacción de asignación. Cada destino tiene su propia fila y su propio ID. El outbox reintenta cada fila con el mismo sobre, fecha, ID e `Idempotency-Key`. Dos emisores pueden enviar el mismo ID antes de registrar el acuse. La unicidad del efecto la garantiza el receptor en su transacción.
- El outbox de P08 entrega el aviso a Hospital solo si la opción está activa y la base de Hospital es HTTPS, con certificado verificable y autoridad admitida por `ciudad.json`. La opción está apagada por defecto. Un destino deshabilitado retiene sus filas pendientes y no bloquea la entrega a P02. [Configuración del ensayo](DESPLIEGUE.md#prueba-conjunta-con-hospital)
- El endpoint común esperado es `POST /v1/eventos`. En el repositorio valida JWT de P01, admite `servicio` o `inspector` y exige que un servicio afirme su propio `origen`. Para `origen: emergencias` se espera el token de servicio de P08. La plantilla devuelve HTTP 200 con `estado: procesado` al confirmar por primera vez y `estado: repetido` al deduplicar. Estos acuses se conocen por el código común. Falta confirmar que la revisión desplegada los devuelve y que el primer 2xx implica un aviso persistido. El emisor considera entregado cualquier 2xx, de acuerdo con el enunciado.
- En `origin/main` (`cb3f2f0`), el hook de Hospital lanza `NotImplementedError` para el aviso y la transacción común revierte el registro. La rama `e08/pacientes-avisos-17dic` (`76f2bd1`) sí contiene un hook que guarda los cuatro datos por ID sin ingresar ni ocupar cama. La revisión de la rama acredita el código disponible, no su despliegue. Hospital debe confirmar el receptor operativo, su autenticación y los acuses en el destino autorizado.

**Confirmación de asignación pendiente.** En el ensayo de ingreso, el profesional de Hospital usa la misma clave para repetir la operación y registra el `id` del HTTP 201 junto al `incidente_id` sintético por el canal acordado. Ese ejercicio puede acreditar el ingreso en P06. Para cerrar el flujo automático aún falta acordar qué decisión toma P08 y cómo recibe o verifica la confirmación que correlaciona el incidente con la actuación de Hospital. Actualmente el adaptador de camas no obtiene esa señal. La prueba local usa una confirmación simulada para ejercitar el punto real de publicación. `incidente.asignado` informa de una asignación ya confirmada y su acuse acredita el aviso, no la asignación ni un ingreso.

**Alcance frente a la ficha.** P08 acredita localmente la consulta de camas y el envío idempotente del aviso. La [ficha P08](../../../docs/fichas/P08_emergencias.md) también exige asignar con P06. El reparto admite que Hospital realice el ingreso, pero para cerrar la exigencia falta demostrar la coordinación y la confirmación de asignación, y que el profesor acepte ese reparto. El requisito para críticos sigue siendo asignarlos o escalarlos en menos de 5 s. El registro del aviso no acredita por sí solo ni esa cota ni un escalado operativo. El 201/202 del alta degradada de P08 es una cuestión distinta.

## Despliegue

En una revisión que incluya el cargador y P08, usad `DOMINIO_CARPETA=11-Centro-de-emergencias-112`, `SERVICIO=emergencias` y `PAREJA=P08`. Las réplicas web, el worker y el vigilante deben montar la misma `DB_RUTA` persistente en la misma máquina. Usad ambos Compose de P08. Cada proceso de la API inicia el emisor propio en el ciclo de vida de `web:app`. El worker y el vigilante arrancan con `operacion` e inicializan el mismo esquema antes de procesar trabajo. El arranque directo de la plantilla usaría el emisor común y perdería el filtro de destinos de P08.

## Mensajes para coordinar las pruebas

La carpeta de P02 en `main` carece de implementación verificable. El contrato de P02 y la confirmación de Manuel son las fuentes sobre ese receptor. Para P06, consultad el [acuerdo actualizado](#acuerdo-actualizado-con-p06-hospital). Acordad con ambos equipos qué revisión sirven y mantened los destinos desactivados hasta confirmar canal protegido, autorización y tratamiento de filas pendientes del outbox.

**Para Manuel · P02**

> Somos Jorge y Miguel, P08. Ya validamos en Azure el token de servicio emitido por P01. ¿Qué canal protegido admite vuestra versión de POST /v1/eventos y qué horario os conviene? Proponemos acordar el sub exacto de usuario-1 o usuario-2 y enviar dos veces el mismo incidente.asignado sintético con igual ID, fecha, cuerpo y clave. ¿Podéis confirmar que aceptáis servicio-emergencias y que el titular verá una sola entrega de prioridad alta? Nos bastan el ID de prueba, las horas, los dos acuses y el recuento en el buzón.

**Para Andrea y Kevin · P06 Hospital**

> Somos Jorge y Miguel, P08. ¿Qué revisión de Hospital sirve GET /v1/camas y el receptor de incidente.asignado? ¿Qué base HTTPS y ventana autorizáis, acepta servicio-emergencias en ambas rutas y qué acuse corresponde a un aviso nuevo y al mismo ID repetido? Proponemos verificar una sola fila de aviso y que no cambien ingresos ni camas. ¿Cómo nos comunica Hospital una asignación confirmada y cómo la relacionamos con incidente_id?

**Criterios y secuencia.** En P02, confirmar con el titular el recuento inicial por ID nuevo y luego los dos acuses y el incremento de uno. En P06, probar primero lectura de camas y después un aviso sintético derivado de una asignación confirmada en el ensayo. Repetir el mismo ID, fecha, cuerpo y clave, verificar una sola fila en Hospital y comprobar que el aviso no modifica ingresos ni camas. Conservar evidencia sintética sin cabeceras Bearer. Si se desconoce el resultado del primer intento, consultar el efecto antes de repetir.

**Para el profesor**

> El OpenAPI publica 201 por crear el incidente. La ficha pide 202 si Hospital falla y el worker consulta después de responder. ¿Qué señal y código se evaluarán? Para críticos, ¿desde qué instante se miden los cinco segundos y qué acción y acuse acreditan la escalada? ¿Podemos recuperar el informe del 11 y las muestras de la ventana para documentar la sonda y confirmar quién coordina pe3-final en el repositorio compartido?
