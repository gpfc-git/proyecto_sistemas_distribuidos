# Defensa P08 · 20 diapositivas

Propuesta de 16–18 minutos. Jorge presenta del 1 al 10, del alta a la recuperación de la cola. Miguel presenta del 11 al 20, de las integraciones al despliegue. El reparto sigue [las responsabilidades del equipo](AGENTS.md) y el historial de la rama. Las demos con dependencias simuladas se anuncian al empezar. Los resultados de la candidata local y los del despliegue autorizado se apoyan en [EVIDENCIAS.md](EVIDENCIAS.md).

## Jorge · Alta, datos y cola

| N.º | Diapositiva y contenido | Guion oral o demostración |
| --- | --- | --- |
| 1 | Centro de Emergencias 112. Recibir avisos, priorizar y coordinar una asignación. | «Empezamos con un aviso que debe sobrevivir incluso si Hospital está caído». Mostrar el estado inicial `recibido`. |
| 2 | Arquitectura. Nginx, dos API, SQLite WAL, worker, vigilante e integraciones. | Seguir una petición desde el balanceador hasta el commit. Mostrar dónde se separa el procesamiento de fondo. Usar el diagrama de [ENTREGA.md](ENTREGA.md#arquitectura-y-límites-de-la-entrega). |
| 3 | API. Alta 201, consulta por propietario o inspector, panel de inspector y auditoría. | Mostrar un cuerpo mínimo y el ID devuelto. El GET refleja el estado actual. La repetición de un POST puede reproducir la respuesta original. |
| 4 | Persistencia. Incidente, entrada de cola e idempotencia comparten transacción. | Mostrar qué van a leer las réplicas tras el commit. Si falla la escritura de la clave, la transacción revierte también el alta. |
| 5 | Idempotencia. Clave por `sub`, huella del cuerpo y ruta. | Mostrar respuesta y cabecera de replay. Comparar misma clave y payload cambiado, que devuelve 409. Explicar la lectura WAL para replays confirmados y la revalidación transaccional para las altas nuevas. |
| 6 | Prioridad. Mayor gravedad primero, después el aviso más antiguo entre iguales. | Demo de 500 leves. El crítico gana la siguiente reserva elegible. El leve más antiguo queda segundo. Una reserva ya tomada puede terminar. |
| 7 | Concurrencia. Lecturas concurrentes, un escritor, reservas con token y vencimiento. | Explicar cómo dos procesos intentan reservar y solo uno gana. Un token vencido protege frente a una confirmación obsoleta. |
| 8 | Plazo crítico. Visibilidad desde POST y desde persistencia. | Mostrar la tabla del ensayo. La prueba con escritor retenido demuestra por qué un alta nueva puede tardar más de 5 s incluso antes de que exista una fila persistida. |
| 9 | HTTP 201 y 202. Contrato vigente, estado inicial y propuesta. | «El 201 actual confirma el registro duradero. La ficha menciona 202 en degradado. Proponemos acordar 202 para las altas válidas pendientes sin añadir una llamada externa». Mostrar también 400, 409 y 503. |
| 10 | Auditoría y pruebas del núcleo. Invariante y recuperación de reserva. | Mostrar `recibidos = asignados + pendientes + cerrados`, la caída de un proceso en el ensayo y el intento 2. Ceder a Miguel con el incidente aún recuperable. |

## Miguel · Operación, integraciones y entrega

| N.º | Diapositiva y contenido | Guion oral o demostración |
| --- | --- | --- |
| 11 | Worker. Toma una reserva y llama fuera de la transacción. | Mostrar el bucle y el backoff persistido de 1, 2, 4, 8, 16, 32 y 60 s. La cola sigue disponible mientras espera Hospital. |
| 12 | Vigilante. Marca local independiente, reglas de 2 y 3 s. | Mostrar el log y la fila persistida en la demo. Explicar qué acción y acuse debe confirmar el profesor para declarar escalado operativo. |
| 13 | P06 Hospital. Respuesta de camas, degradado y admisión pendiente. | Ejecutar la demo de caída y recuperación simuladas. El GET de camas puede volver a responder y el incidente seguir en `recibido` hasta que exista una confirmación de ingreso. |
| 14 | P02 Notificaciones. `incidente.asignado`, outbox e idempotencia. | Mostrar el sobre, el destinatario `llamante` y la prioridad alta. Simular pérdida de acuse y repetición del ID. Explicar que el buzón real sigue pendiente de canal protegido y confirmación de P02. |
| 15 | P01 y transporte. RS256, JWKS, caducidad y roles. | Comentar el 200 real de P01 desde Azure. Mostrar evidencia sin credenciales. Explicar la caché en cada proceso y que un destino desactivado se excluye antes de seleccionar el lote. |
| 16 | Docker y Azure. Dos API, nginx, worker y vigilante. | Mostrar los servicios y la revisión efectiva registrada. Distinguir las dos réplicas, el healthcheck Docker de 5 s y la sonda de ciudad de 2 s aún por acreditar. |
| 17 | Observabilidad. Salud, métricas RED y logs JSON. | Mostrar `/salud/listo`, `/info` y `/metricas`. Correlacionar por ID de incidente un alta, un intento y una marca. Las métricas se leen por proceso, según quién atienda. |
| 18 | Operación degradada de infraestructura. Caída de una API y reinicio. | Distinguir tres fallos: el bloqueo al activar WAL, las IP obsoletas de nginx y la selección agotada o invalidada durante el cambio DNS. Mostrar el arranque corregido y las trazas de continuidad. Un 502/504 que se recupere sigue siendo una interrupción observada. |
| 19 | Copia y restauración. WAL, integridad, replay y outbox. | Ejecutar el ensayo restaurado. Mostrar tres incidentes, replay 201, segundo intento y mismo ID del evento. Explicar el punto de copia y la reconciliación de commits y efectos posteriores. |
| 20 | Resultados y cierre. Qué está demostrado y qué queda pendiente. | Cerrar con el invariante, el 200 de P01 y los resultados locales. Enumerar próximos acuerdos con profesor, P06 y P02 y la validación de la sonda de ciudad. |

## Preguntas probables

| Pregunta | Respuesta |
| --- | --- |
| ¿Qué pasa con una emergencia crítica entre 500 leves? | Gana la siguiente reserva elegible. La prioridad opera al reservar y no interrumpe una llamada en curso. |
| ¿Podéis garantizar cinco segundos desde HTTP? | Una petición nueva necesita el escritor SQLite para persistirse. Si otro escritor lo retiene más de cinco segundos, el commit duradero tampoco puede ocurrir en ese plazo. La evidencia desglosa ambos intervalos y mide la marca local. |
| ¿Por qué devolvéis 201 si la ficha dice 202? | El OpenAPI fija 201 para el recurso creado. La ficha menciona 202 en degradado. Acordaríamos 202 tras el commit para las altas pendientes. 202 tampoco corresponde cuando la petición no se pudo validar o persistir. |
| ¿Qué pasa si se pierde el acuse del POST? | El cliente reintenta con la misma clave y cuerpo. Si la transacción confirmó, se reproduce su respuesta. Si revirtió, el reintento puede crear el incidente una sola vez. |
| ¿Se duplica un aviso si cae el emisor? | El outbox reenvía el mismo ID. El receptor debe deduplicar por ese ID y guardar la deduplicación y su efecto juntos. La prueba local demuestra el comportamiento simulado. |
| ¿Tener camas significa que se asignó el paciente? | La consulta devuelve disponibilidad. Hace falta la admisión autorizada y una referencia confirmada antes de cambiar el estado a `asignado`. |
| ¿Qué pasa si Identidad cae o rota claves? | Un token vigente con un `kid` conocido puede verificarse con la clave en caché. Un `kid` nuevo necesita refrescar JWKS. Emitir otro token requiere que P01 responda. |
| ¿Se pierde lo ocurrido después de una copia? | La copia solo contiene el estado confirmado hasta su punto de captura. Antes de usar una restauración en producción se reconcilian las altas posteriores y los efectos remotos aceptados. |
| ¿Parar una réplica prueba despliegue sin interrupción? | La prueba mide pérdida de una API con la otra activa. La sustitución simultánea de contenedores exige medir otra ventana. En el despliegue a la PR #79 hubo fallos observados por la sonda. No se conserva una serie que permita verificar la duración. |
| ¿Dónde tenéis el menor riesgo para la defensa? | Usar localmente Incidentes, auditoría, prioridad, la pérdida de acuse simulada y la restauración. Presentar Azure y P01 con la evidencia registrada. Para enseñar P02 o P06 real hace falta autorización y coordinación específica. |
