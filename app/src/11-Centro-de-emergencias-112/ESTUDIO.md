# Del aviso al acuse · guía para Jorge y Miguel

## Primera vuelta sin ordenador

Un sistema distribuido reúne procesos que intercambian mensajes y pueden fallar por separado. El 112 puede guardar un aviso mientras Hospital está caído. También puede perder la respuesta de Notificaciones después de que llegue el aviso. La primera situación exige guardar trabajo. La segunda exige reconocer una repetición. Esas dos decisiones explican gran parte del servicio.

Dibujad cuatro fronteras. El móvil habla con nginx en el puerto 80. Nginx reparte entre dos contenedores API con dos procesos Uvicorn por contenedor. Los cuatro procesos, el worker de asignación y el vigilante comparten SQLite en un volumen de la VM. P01, P06 y P02 son servicios distintos con bases y permisos propios. Una transacción de P08 termina en su archivo SQLite.

## Seguid el caso sintético A

1. **Identidad real acreditada para el servicio**. P01 emitió un JWT de P08 en Azure. Para el ejemplo de ciudadano empleamos una identidad sintética en local. La API toma el identificador de clave, consulta la caché y valida firma, sujeto y caducidad. Pasa después a comprobar permisos.
2. **Alta probada localmente**. Un ciudadano envía ubicación «Sector A», gravedad 5, descripción «Aviso de prueba» y clave K. La petición no lleva paciente. Un aviso sobre otra persona es perfectamente posible. El servidor obtiene el dueño del sujeto autenticado.
3. **Una sola escritura lógica**. Al insertar el incidente, un trigger añade la entrada de cola. Se guarda la respuesta con el mismo commit. El móvil pierde la respuesta y repite K. Recibe el mismo id y 201. Una descripción distinta con K produce 409. Un segundo ciudadano tiene otro espacio de claves.
4. **Prioridad y recuperación**. Hay 500 leves listos. El siguiente turno disponible toma A, genera un token de reserva interno distinto del JWT y lo protege durante seis segundos en el worker. Si el trabajador muere, el siguiente puede recuperar A al vencer. Si el primero reaparece, su token antiguo ya no permite confirmar.
5. **Dos caminos**. El worker consulta camas fuera de la transacción y difiere el trabajo si falta confirmación. En paralelo el vigilante puede marcar A a los tres segundos de edad o desde los dos tras reprogramar. Una marca visible en SQLite deja el incidente pendiente. El aviso externo y su acuse requieren acuerdo.
6. **Frontera real**. P06 y P02 están desactivados en Azure. Incluso habilitando camas, el adaptador devuelve pendiente si ve disponibilidad. El contrato de ingreso exige un profesional. Falta un flujo autorizado para correlacionar paciente, aviso e ingreso.
7. **Final simulado**. En la prueba, un adaptador devuelve asignación y referencia. El worker comprueba que la reserva sigue vigente y confirma estado, instante y aviso de outbox juntos. La referencia se exige para confirmar, pero el esquema actual no la guarda. Una integración definitiva debe persistirla para reconciliar una respuesta perdida.
8. **Entrega simulada**. Se envía el evento E a P02. Si se pierde el acuse, se conserva E y se repite el mismo cuerpo y clave. El simulador produce un solo efecto. En la prueba real hay que comprobar el buzón. Volved a contar A una sola vez, entre los asignados.

## Segunda vuelta con el código

| Pregunta | Dónde mirar | Experimento o evidencia |
|---|---|---|
| ¿Qué se inicia? | `web.py` monta el panel y el ciclo de vida. `operacion.py` elige worker o vigilante. `inicializacion.py` habilita WAL y publica el esquema | `test_e11_inicializacion.py`, antes 21 fallos de 60 y después 60 correctos |
| ¿Qué se acepta? | `modelos.py` define datos estrictos. `http_incidentes.py` gestiona Bearer, errores y tamaño. `dominio.py` une rutas, esquema y permisos | `test_e11_incidentes.py`, distinguir 400, 401, 403, 409 y 503 |
| ¿Qué se guarda? | `repositorio.py` crea, lee y clasifica. `cola.py` inserta por trigger, reserva, difiere, confirma y marca. `app/comun/db.py` proporciona transacciones | `test_e11_cola.py`, hacer un dibujo del commit y los dos rollbacks |
| ¿Cómo se evita esperar por red con el escritor tomado? | `worker.py` separa reserva y confirmación. `integraciones.py` interpreta camas y construye avisos. `vigilante.py` comprueba vencimientos | `test_e11_integracion_miguel.py` y demos de [DEMO_PRO.md](DEMO_PRO.md) |
| ¿Cómo sale un evento? | `outbox.py` filtra destinos antes del lote. `transporte.py` valida el catálogo, gestiona token y circuito. `autenticacion.py` verifica JWT entrantes | `test_e11_integraciones_miguel.py`, desactivación, acuse perdido y rotación |
| ¿Qué podemos observar? | `panel.py` agrupa una instantánea. `app/comun/proteccion.py` mide RED por proceso. `nginx.p08.conf` registra intentos. `compose.p08.yaml` fija topología | `test_e11_panel_miguel.py` y `test_e11_observabilidad_miguel.py` |
| ¿Cómo volveríamos? | `pruebas/copia_sqlite.py` usa backup, verifica integridad, referencias y cola. `pruebas/ensayar_restauracion.py` arranca con una copia separada | [DESPLIEGUE.md](DESPLIEGUE.md) y [EVIDENCIAS.md](EVIDENCIAS.md) |

## Preguntas de defensa

### Datos y API

1. **¿Por qué SQLite y no PostgreSQL?** Un único host con volumen compartido permite transacciones locales y despliegue sencillo. PostgreSQL cobraría sentido para separar hosts y gestionar más escritores. También exige operar otro servicio.
2. **¿Qué pasa si dos API escriben juntas?** BEGIN IMMEDIATE serializa escritores. La segunda espera y vuelve a comprobar la clave o la reserva. Si vence su espera puede fallar. WAL permite que lectores consulten la versión confirmada.
3. **¿Qué garantiza K?** Dentro del mismo sujeto, ruta y cuerpo, el alta confirmada conserva código, respuesta e ID. Una clave distinta puede crear otro incidente aunque el texto sea idéntico.
4. **¿Y si ambos replays leen ausencia?** La consulta rápida solo termina si encuentra el resultado. Una ausencia obliga a pasar por la segunda consulta bajo transacción de escritura.
5. **¿Qué pasa si cae la API justo después del commit?** El cliente desconoce el resultado. Repite con la misma clave y recibe la respuesta guardada.
6. **¿Y si cae antes de persistir la clave?** El incidente y la cola pertenecen a la misma transacción. Una excepción antes de confirmar revierte los tres efectos.
7. **¿Puedo consultar cualquier ID que conozca?** La API compara el dueño con el sujeto validado o exige inspector. Un ID aleatorio ayuda a identificar recursos, la autorización se decide aparte.
8. **¿Diferencia entre 401 y 403?** El primero cubre credencial ausente, inválida o caducada. El segundo cubre identidad válida sin permiso para esa operación.
9. **¿Cuándo usaríais 202?** Cuando la aceptación sea durable y quede procesamiento pendiente según la política acordada. El contrato publica 201 por crear el recurso. Hay que fijar cómo se conoce la degradación antes de responder y conservar el código en replays.
10. **¿Qué devuelve una base bloqueada?** Un bloqueo transitorio puede resolverse dentro del plazo. Si la ruta detecta indisponibilidad devuelve 503 con Retry-After. El proxy puede agotar antes su lectura y producir 504. El cliente conserva K.

### Cola y plazos

11. **¿Dos workers pueden reservar A?** Ambos pueden verlo en lectura, pero cada uno revalida al tomar el escritor. La primera reserva vigente excluye A para la segunda.
12. **¿Y si muere el worker?** Tras vencer reserva_hasta se puede reservar de nuevo. El nuevo token impide confirmar con el anterior. El efecto externo exige su propia deduplicación.
13. **¿Por qué separar worker y vigilante?** Una consulta lenta de camas bloquearía la revisión de plazos si ambas tareas fueran secuenciales. Los dos procesos aún comparten el escritor de SQLite.
14. **¿Qué ocurre tras 500 leves?** El crítico gana la siguiente reserva elegible. El trabajo ya iniciado continúa. La prueba obtuvo primero el crítico y después el leve más antiguo.
15. **¿Cómo se desempata?** Gravedad descendente, creación ascendente y rowid ascendente. Se filtran antes las reservas en vigor y los reintentos aún no disponibles.
16. **¿Puede haber inanición?** Sí. Un flujo sostenido de críticos puede aplazar leves. Una política de envejecimiento requeriría decidir con el profesor cómo conservar la prioridad clínica.
17. **¿Cuándo actúa el vigilante?** Busca hasta cien casos por lote con cadencia de 0,1 s. Anticipa dos segundos respecto al vencimiento y tres tras reprogramar. Esos umbrales permiten empezar, sin fijar una cota final.
18. **¿Por qué una reserva de seis segundos si el plazo es cinco?** La reserva controla exclusión del intento de asignación. El vigilante también inspecciona incidentes reservados. Puede escalar localmente mientras el intento sigue en curso.
19. **¿Garantizáis cinco segundos desde HTTP?** No. Una retención de 5,2003 s retrasó una alta a 5,2602 s. El vigilante aún no podía leer el incidente nuevo. En dos ejecuciones integradas de la candidata, cuatro de 32 marcas alcanzaron o superaron el plazo.
20. **¿El reloj se inicia al confirmar?** El código calcula creado dentro de la transacción. El medidor conserva el instante del POST y observa el alta desde otra conexión. Esa primera lectura aproxima visibilidad y tiene error de sondeo.
21. **¿Qué significa escalado operativo?** Proponemos canal a un responsable con identificación, hora, acuse y reintento. Hoy tenemos marca y log local. El profesor debe concretar qué acepta.
22. **¿Puede perderse el escalado si se reinicia el vigilante?** Si el commit terminó, la marca permanece y se retira el vencimiento. Si cayó antes, el próximo ciclo lo vuelve a encontrar. Un log puede faltar si el proceso cae tras confirmar.

### Integraciones

23. **¿Qué pasa con Hospital caído?** La recepción funciona independientemente. La reserva se reprograma con espera de 1, 2, 4 segundos hasta 60. Sigue en recibido. La demostración usó timeouts simulados.
24. **¿Cómo funciona el circuito?** Para P06 y P02 se registran errores HTTP de servidor, 429 y transporte. Cinco fallos abren el circuito común durante 30 s. Cada proceso mantiene su propio estado. Un fallo al obtener el token ocurre antes de llamar al destino.
25. **¿Dos segundos es el máximo del flujo?** HTTPX limita fases de red. Emitir el token, consultar y esperar la próxima reserva son etapas separadas. Tampoco un límite para iniciar otro intento acota toda la respuesta.
26. **¿Por qué no asignar si hay camas?** Otro proceso puede ocuparlas. Solo Hospital confirma la admisión y asigna una cama de forma atómica en su base.
27. **¿Sirve el llamante como paciente?** Podría llamar por un tercero. P06 debe identificar de manera autorizada al paciente sintético y un profesional debe realizar el ingreso.
28. **¿Qué pasa si P06 confirma pero perdemos el acuse?** La propuesta persiste una clave estable antes de salir y pide a P06 el mismo resultado. Falta acordar devolución y conciliación de la referencia.
29. **¿Qué garantiza el outbox?** La asignación y la intención de aviso se confirman juntas. El envío final depende de recuperación del receptor, transporte y configuración válida.
30. **¿Cómo evitáis dos notificaciones?** Repetimos el ID del evento y el destinatario. P02 tiene que registrar el ID junto con su efecto. Verificaremos dos acuses y una sola entrada en el buzón.
31. **¿Al menos una vez equivale a exactamente una?** Pueden existir dos envíos por pérdida de acuse o emisores simultáneos. El efecto único depende del receptor y de cuánto conserve la deduplicación.
32. **¿Qué acredita un 2xx?** El emisor lo trata como acuse y marca enviado. Para demostrar la entrega hay que consultar el buzón autorizado. Una respuesta 2xx incorrecta del receptor podría ocultar un error.
33. **¿Qué impide que un destino inactivo frene los demás?** Se filtran destinos habilitados antes de limitar a 20 filas. Con 21 deshabilitadas se procesó la activa y las demás conservaron su ID e intentos.
34. **¿Cómo se rotan las claves?** P01 publica claves con kid. P08 valida RS256 localmente, conserva JWKS diez minutos y fuerza refresco ante un kid desconocido. El solapamiento de claves se ensayó en local.
35. **¿Y si Identidad cae?** Se pueden verificar tokens vigentes para claves conocidas. Si falla el refresco conservamos las claves y acortamos la caché a 30 s. Un proceso frío o una clave nueva depende de P01.
36. **¿Cómo se renueva un token saliente?** Se reutiliza hasta el margen de 60 s. Ante 401 se invalida si sigue siendo el utilizado. El siguiente intento pide uno nuevo por HTTPS.
37. **¿Qué se ha integrado realmente?** P01 emitió y permitió verificar un token de servicio desde Azure. Hospital y Notificaciones se demostraron con simuladores. En producción ambos destinos siguen desactivados.

### Operación y evidencia

38. **¿Por qué DNS dinámico?** El alias api sigue igual cuando cambia la IP. Un upstream estático conserva la dirección antigua. La zona compartida y la actualización por DNS Docker permiten renovar destinos.
39. **¿Por qué DNS solo fue insuficiente?** Durante la retirada puede quedar una IP obsoleta. Acortamos conexión a 300 ms, permitimos dos intentos con ventana de inicio de un segundo y una nueva selección temprana para GET y HEAD.
40. **¿Repetís todos los POST?** Un fallo tras enviar la petición deja incierto el resultado. La ruta de recuperación adicional solo admite lecturas. El cliente de alta puede repetir K.
41. **¿Qué arregló el arranque en frío?** Varias conexiones intentaban activar WAL a la vez. Se reabren tras BUSY o LOCKED con límite de diez segundos y se confirma el esquema completo de forma atómica. Pasamos de 39 a 60 éxitos de 60.
42. **¿Qué significa 429?** El cliente debe reducir ritmo y respetar Retry-After. La API aplica una cubeta por proceso. Nginx protege por IP con cupos separados. Una cuota global por sujeto sigue abierta.
43. **¿Por qué varía el p99 al refrescar?** Cada proceso mide su ventana. La sonda observa el recorrido desde fuera. Una media de percentiles por proceso tampoco reconstruye el percentil global.
44. **¿Qué ocurre si cae toda la VM?** Se pierden simultáneamente proxy, API y acceso al volumen. Las réplicas cubren fallos parciales. Recuperar el host exige infraestructura y copia disponible fuera del fallo.
45. **¿Cómo restauraríais?** Backup SQLite a archivo nuevo, integridad, claves y cola, restauración aislada, comparar IDs y replays, reconciliar escrituras posteriores. Un rollback de software conserva el volumen activo.
46. **¿Basta con que cuadre el contador?** Si desaparece una fila, también baja el total calculado. Conciliamos los IDs aceptados de forma independiente, los de la copia y el inventario final, además de comprobar categorías.
47. **¿Duró el corte quince segundos?** Los 15 segundos abarcan la sustitución y la verificación. Desde la VM se observaron 16 fallos consecutivos y 10,229 segundos del primer fallo al siguiente HTTP 200. Entre sondas queda indeterminada la duración exacta del corte.
48. **¿Qué aporta el panel de analítica?** Cuenta abiertos por gravedad y promedia duraciones con asignación registrada. Sin observaciones devuelve null. Un cero inventaría asignaciones instantáneas.
49. **¿Qué cambiaríais primero?** Completar el circuito de admisión con P06 y acreditar escalado externo. Después medir de nuevo la cola y valorar separar almacenamiento si el escritor sigue limitando el plazo.
50. **¿Qué hizo cada uno?** Jorge explica el commit del alta, la reserva, WAL y la recuperación del proxy. Miguel explica la consulta, el worker, el vigilante, el panel y el transporte. Ambos deben poder seguir una petición completa y justificar la evidencia que aportaron.

## Contribuciones verificables

Se inspeccionaron autores de commits funcionales sin merges y sus archivos, el histórico de las PR y el registro de operación. Para repetirlo, usar `git log --no-merges --format="%h %an %s" -- app/src/11-Centro-de-emergencias-112 tests/test_e11_*.py` desde la raíz y `git show --stat SHA`. Las revisiones y ejecuciones comunicadas se distinguen de la autoría. Los commits conjuntos agrupan trabajo de ambos. Sin partes de horas, un porcentaje de esfuerzo sería engañoso.

| Área | Jorge Tort | Miguel Tort |
|---|---|---|
| Núcleo y pruebas | `be0c71a`, `5f14612`, `4a612ae`. Alta, modelos, idempotencia, cola, prioridad, auditoría y estabilización multiproceso | `224cbf6`, `916beff`. Adaptadores, worker, vigilante, panel y pruebas integradas |
| Operación e integración | `703d513` publica la dirección de emergencias en la PR 66. Demos, pruebas y despliegue en Azure comunicados por Jorge | `084a3bf`, `fd8406c`, `d99a1ed`, `dfd6719`. Compose, mediciones, catálogo, transporte y JWKS |
| Fiabilidad y documentación | `4c33b21`, `4bc7a73`, `8a07c91`, `7fb02eb`, `8dfc51b`. Replay, outbox, WAL, DNS, pruebas de sustitución y reinicio | `34ad1c5`, `94bd489`, `7111dbb`. Restauración, matriz, diagnóstico y documentación de P01 en Azure |
| Validación y revisiones | Integración y estabilización en PR 27 y 63. Operación P01 y 10/10 sobre la fusión. La autoría de una fusión no acredita revisión | PR 73, 79 y 91. Revisión independiente de la 92, reporte de fallos y segunda serie 10/10 comunicada. Falta adjuntar el resumen original de su serie |

**Ensayo cruzado**. Jorge dibuja el ciclo de reserva y luego explica la caché de Miguel. Miguel reconstruye un replay y explica qué se conserva al volver de versión. Ambos practican las preguntas 19, 28, 42 y 46 con los datos delante y luego sin apuntes. Terminad con tres minutos de preguntas alternas. Cada respuesta debe identificar una decisión, una prueba y su límite.
