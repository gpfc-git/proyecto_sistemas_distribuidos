# Evidencias · Pareja P04 (equipo 04) · Banco

[![ci](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml/badge.svg?branch=e04%2Fcuentas-transferencias)](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml)

[Panel RED en directo](https://banco-evo.tailc3d68f.ts.net/panel/) · [QR de la clase](evidencias/QR-panel.svg) · [Prueba del respaldo](evidencias/C5-relevo.svg)

Una fila por hito. **Hecho**: está en el código y probado. **Parcial**: falta lo que se indica. **Pendiente**: sin hacer.

Las pruebas se ejecutan desde la raíz con `python -m pytest -q app/src/04-Banco`. El 18/12 pasaron 95 en Windows, incluidas 32 del panel. Una prueba adicional de `fcntl` requiere Linux. La [CI de la rama con el panel actualizado](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/50184103503) pasó en Linux. Lo que pone «en la máquina» se probó en el despliegue del Banco, con 2 réplicas detrás de nginx.

| Hito | Sesión | Estado | Qué hemos hecho | Commit | Prueba | Captura |
|---|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | Hecho | Todos los POST de dinero exigen `Idempotency-Key`. La misma clave con el mismo cuerpo devuelve la misma respuesta y mueve el dinero una sola vez; con otro cuerpo, 409. Las llamadas a otros servicios tienen un plazo de 2 s y los avisos se reintentan con la misma clave y el mismo cuerpo. | `4f9ae3d`, `1bf234e`, `55065a2`, `021eff1` | [`test_dominio.py`](test_dominio.py): `test_claves_repetidas`, `test_cargo_repetido_cobra_una_vez`, `test_abono_repetido_abona_una_vez`, `test_misma_clave_otro_cuerpo_409_en_todos_los_post` | [C1](#c1--idempotencia) |
| API según el contrato OpenAPI | S3, S4, S7 | Parcial | Las 6 rutas de la ficha con sus permisos: la cuenta solo la ven su titular y el inspector, y los cargos y abonos solo los pide Pagos. Las réplicas comparten el estado contable en SQLite. Cada proceso mantiene sus propios contadores. Nuestro comprobador superó 141 de 141 verificaciones sobre las 12 rutas del contrato de esta rama. Encontró que aceptábamos `Idempotency-Key` de más de 100 caracteres y lo corregimos. Falta la salida de `conformidad.py` del profesor. | `4f9ae3d`, `8676996`, `5e98aa9`, `12b11c1`, `e59a06e`, `a70f847`, `d6bf5be` | [`test_contrato_banco.py`](test_contrato_banco.py): `test_el_banco_cumple_su_contrato`; [`test_dominio.py`](test_dominio.py): `test_rutas_del_banco_declaradas`, `test_consulta_permisos`, `test_cargo_solo_pagos_y_cuentas_validas` | [C2](#c2--contrato) · [salida completa](https://github.com/user-attachments/files/36515642/c2-contrato.txt) |
| Concurrencia sin carreras | S5, S6 | Hecho | Cada movimiento va en un `BEGIN IMMEDIATE` y descuenta con `UPDATE … WHERE saldo_cent >= ?`; además la tabla no admite saldos negativos. En la máquina (12/12): 30 rondas de dos transferencias a la vez con saldo para una, siempre un 201 y un 409. | `12b11c1`, `4b3ca57` | [`test_dominio.py`](test_dominio.py): `test_concurrencia_50_transferencias_saldo_para_10` (50 a la vez: 10 pasan, 40 dan 409 y el saldo queda en 0) | [C3](#c3--concurrencia) |
| Eventos con outbox, sin perder ni duplicar | S8 | Hecho | `movimiento.registrado` se guarda en el outbox en la misma transacción que el movimiento. Un evento puede enviarse más de una vez, siempre con el mismo id, y Hacienda descarta los repetidos. En la máquina (12/12), con Hacienda caída: 10 transferencias con 201 y 21 eventos en espera; al volver, 0 pendientes en 44 s. En la primera comprobación del 17/12 constaban 37 de 37 eventos y 37 de 37 avisos enviados. El corte posterior tenía 41 de cada tipo, sin pendientes. | `e0fede6`, `7656d16` | [`test_dominio.py`](test_dominio.py): `test_deposito_avisa_a_hacienda`, `test_transferencia_guarda_un_aviso_por_titular`, `test_avisos_se_envian_y_se_reintentan_con_la_misma_clave` | [C4](#c4--hacienda-caída) |
| Datos y decisión CAP | S9 | Hecho | [Una sola máquina escribe](#decisión-cap-y-copia-de-seguridad). Relevo automático entre dos viviendas con la misma URL y copia asíncrona. | `27176fd` (versión probada) y `7bd90ff` (observación del relevo) | Parada controlada del Banco el 17/12. El respaldo arrancó solo y atendió el GET público. EVO volvió tras la conciliación. | [C5 · Respaldo activo](evidencias/C5-relevo.svg) · [Vuelta](evidencias/C5-vuelta.svg) |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | Hecho | En cinco ensayos aislados del 18/12 con cuatro clientes, dos réplicas, una y de nuevo dos, nginx atendió 192 peticiones sin 5xx. El libro registró 120 transferencias y ningún duplicado en 15 reintentos. La parada fue entre lotes. La prueba de caída durante una operación se hizo por separado, sin nginx. | `a49483e`, `e0fede6`, `7656d16` y `8f38952` | [Ensayo reproducible](ensayo_s10.py) · [Pruebas de las colas](test_s10.py) · [Caos local](test_caos.py) | [Resultados](evidencias/S10-concurrente.txt) · [C6](#c6--límite-429) · [C4](#c4--hacienda-caída) |
| Arranque, salud y reinicio | S11 | Hecho | Compose inicia dos réplicas y nginx. En producción, el coordinador exige permiso de escritura antes de reabrir el Banco. | `37e4d43` (plantilla inicial) y [Compose del Banco](compose.banco.yaml) | `docker compose ps` y GET público `/salud/listo` tras el relevo. | [C7 · Dos réplicas sanas](evidencias/C7-salud.svg) |
| Analítica o cómputo por lotes | S12 | Hecho | `GET /v1/analitica` (rol inspector): movimientos e importe medio por tipo, volumen de las últimas 24 horas con actividad y las 5 cuentas con más movimientos. Además recalcula el saldo de cada cuenta sumando sus movimientos y señala las que no cuadran. Es una ruta nueva y solo lee. | `cc0ed11` | [`test_analitica.py`](test_analitica.py): `test_resumen_de_los_movimientos`, `test_detecta_un_saldo_que_no_sale_de_los_movimientos` | [C10](#c10--analítica) |
| Métricas, registros y alertas | R4 | Parcial | [Panel público](https://banco-evo.tailc3d68f.ts.net/panel/) con ruta, HTTP, latencia, contadores por proceso, tráfico de nginx y cuadre del libro activo. Falta la captura de la ronda final del profesor. `/metricas` (17/12, una de las réplicas: 21060 peticiones, 0 errores 5xx, p99 de 3,4 ms) y registros JSON con `id_peticion`. **Alerta:** un hilo del Banco revisa cada 10 s tres reglas: más de 50 eventos sin entregar a Hacienda en el outbox, dinero descuadrado y saldos negativos. Al saltar escribe una línea `ALERTA …` de nivel ERROR en el registro JSON y otra `alerta resuelta …` al terminar, solo al cambiar de estado. `GET /v1/alertas` (inspector) enseña las activas. Lee todo en una sola transacción: sin ella, un depósito entre dos consultas daba falsas alarmas con carga (18 de 2016); con ella, 0. Con 2 réplicas × 2 procesos la misma alerta puede salir hasta 4 veces. En local, con el límite a 0, un depósito sin Hacienda la hace saltar en menos de 10 s. | `f216d99`, `33b13c8`, `352259a`, `7bd90ff`, `be75c49` | [`test_dominio.py`](test_dominio.py): `test_alerta_outbox_salta_y_se_apaga`, `test_alerta_dinero_descuadrado`, `test_alerta_no_da_falsas_alarmas_con_depositos_en_marcha`, `test_al_arrancar_se_lanzan_avisos_y_alertas` | [C8](#c8--métricas-y-alerta) |
| CI en verde y prueba de caos propia | R5 | Hecho | La CI ejecuta las pruebas y construye la imagen en cada push. [CI de la corrección S10](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/50182037028). El ensayo de nginx se ejecutó aparte en Docker. Caos propio, también en la CI: dos réplicas reales, 80 transferencias con 8 hilos, Hacienda y Notificaciones caídas, y matamos una réplica a mitad. Las 80 acaban en 201, el dinero cuadra, los 161 eventos esperan en el outbox y la réplica vuelve con los mismos datos. | `8f38952` | [`test_caos.py`](test_caos.py): `test_matar_una_replica_en_plena_carga_no_descuadra_el_dinero` | [C9](#c9--ci) |

## Integridad

La auditoría de la rama calcula los siete indicadores con una sola sentencia SQLite. Antes, un depósito confirmado entre dos consultas podía producir un descuadre aparente. La prueba `test_auditoria_usa_una_sola_lectura` falló antes de la corrección `87484c9` y pasó después. C5 probó la versión `27176fd` el 17/12. El 18/12 instalamos `a49483e` en ambos equipos, con la corrección de auditoría incluida.


| Invariante | Cómo se protege | Comprobado |
|---|---|---|
| Ningún saldo negativo | `UPDATE … WHERE saldo_cent >= ?` y `CHECK (saldo_cent >= 0)` | 17/12: 0 cuentas en negativo |
| Suma de saldos = total depositado | El cargo pasa el dinero a una cuenta puente y el abono lo saca de ella. Un abono sin cargo previo da 409 | 17/12: 10202000 = 10202000 céntimos. `test_auditoria_cuadra_con_cargos_y_abonos` |
| Una petición repetida mueve el dinero una vez | `Idempotency-Key` guardada en la misma transacción | Pruebas de S2 y S7 |

## Decisión CAP y copia de seguridad

Las dos réplicas de la API de EVO usan el mismo SQLite en modo WAL. La segunda vivienda aloja la pasarela pública, el coordinador y la copia del Banco. **El respaldo se activa automáticamente** si vence el permiso del principal, la comprobación directa de EVO falla y hay una copia válida. Si la pasarela aún no puede identificar un escritor disponible, contesta 503.

- **Copia.** Cada cinco minutos EVO crea una copia consistente con `.backup`. Al minuto siguiente la envía por SSH. El receptor valida la antigüedad, SHA-256, `integrity_check`, las claves foráneas y el cuadre por cuenta antes de sustituir la copia. Normalmente tiene entre uno y seis minutos de antigüedad. Puede ser mayor si un envío falla. Con más de 20 minutos se bloquea el relevo.
- **Partición de red.** Priorizamos un único escritor. EVO deja de servir si no renueva el permiso en unos 52 segundos. El respaldo comprueba el estado cada minuto y espera al menos 105 segundos desde la última renovación. Después tiene que arrancar. Las escrituras posteriores a la última copia pueden faltar. La copia asíncrona no garantiza pérdida cero.
- **Vuelta.** El respaldo detiene primero las escrituras. Comparamos el libro de partida, el de EVO y el de vuelta. Si ambos lados cambiaron de forma incompatible, guardamos las dos bases y el respaldo sigue activo hasta conciliarlas. La prueba local con 12,50 € verificó el retorno de un movimiento nuevo y el reintento sin duplicarlo.
- **Límite.** El despliegue cubre la pérdida de la vivienda de EVO. Si se pierde la máquina del compañero, se pierden la entrada pública y la renovación de permisos. Un latido ausente por sí solo no distingue un apagón de una partición.

La [prueba C5](#c5--copia-de-seguridad) se hizo en el despliegue real, fuera de la franja del profesor, con datos de la práctica. El ensayo del 13/12 fue anterior y usó datos de prueba.

## Ensayo del 11 de diciembre

El 11/12 el profesor repasó con nosotros, en clase, el estado del Banco. Fue una revisión rápida y con muchos temas a la vez, así que no tomamos notas detalladas ni guardamos un informe de la sonda de ese día. Le enseñamos la estructura del proyecto, la idempotencia, los acuerdos con los otros grupos ([`ACUERDOS.md`](ACUERDOS.md)) y nuestro plan por sprints ([`PE3_Sprints.md`](PE3_Sprints.md)). Lo miró por encima, nos dijo que íbamos por buen camino y nos resolvió dudas. Nos sirvió sobre todo para enfocar lo que quedaba.

| Qué nos hizo el profesor | Qué vimos | Qué faltaba | Qué cambiamos (commit) |
|---|---|---|---|
| Revisión del proyecto y del plan por sprints, con preguntas y resolución de dudas | Íbamos según el plan y las pruebas pasaban | Algunas tareas del sprint sin cerrar ni subir | Al acabar la clase cerramos lo pendiente del sprint y lo subimos: idempotencia en todos los POST de dinero (`021eff1`), abonos emparejados por `pago` (`55065a2`), avisos por Notificaciones (`7656d16`) y el plan al día (`484898f`) |

## Servicio en marcha, del 14 al 17 de diciembre

Nuestro vigilante consultó la URL pública una vez por minuto del **14/12 a las 09:00 al 17/12 a las 18:21**, hora de Madrid. La ventana termina antes del cambio de pasarela y de C5. Estas cifras son del equipo. No disponemos de los resultados oficiales de la sonda ni de su puntuación de conformidad sobre 14.

| Medida | Resultado | Cálculo |
|---|---:|---|
| Disponibilidad observada | 98,12 % | 4.790 de 4.882 minutos con éxito. Incluimos 21 recuperados al segundo intento. Un minuto sin registro cuenta como fallo. |
| p50 / p95 | 303 ms / 1.210 ms | Duración de las respuestas públicas correctas, incluida la red. |
| p99 | **3,7 s** | Ordenamos las 4.790 duraciones correctas y tomamos el índice 4.742 desde cero, parte entera de 0,99 × 4.790. El dato fue 3,683551 s. |
| Peor intervalo entre éxitos | **27 min** | El 14/12 entre 18:41 y 19:08, con 26 minutos fallidos entre las dos respuestas correctas. El Banco seguía atendiendo en local. |

[Medidas por minuto](evidencias/vigilante.csv) y [cálculo reproducible](evidencias/medir.py). Ejecutar `python app/src/04-Banco/evidencias/medir.py` desde la raíz. `200r` indica éxito tras reintento. Los tiempos vacíos indican una muestra ausente. El p99 de `/metricas` mide la latencia interna de un proceso y usa otro conjunto de peticiones.

| Cuándo | Qué pasó | Qué comprobamos |
|---|---|---|
| 14/12, 17:55 a 18:16 | Incidente eléctrico de 21 minutos con reinicios y recuperación intermitente. | La base volvió íntegra, sin eventos pendientes. Este intervalo es distinto del corte de red. |
| 14/12, 18:42 a 21:41 | Cortes de red intermitentes. | La máquina seguía respondiendo en local durante el peor intervalo de 27 minutos entre éxitos públicos. |
| 15/12, 23:55 a 16/12, 00:05 | Reinicio de la máquina. | El Banco volvió a atender peticiones. |

## Ronda final del 18 de diciembre

Durante la intervención del profesor, abriremos el [panel RED](https://banco-evo.tailc3d68f.ts.net/panel/) y guardaremos una captura con la hora, la ruta y los resultados observados. Las imágenes del día 17 corresponden a nuestras pruebas. No atribuimos al profesor las incidencias del vigilante.

## Capturas

El 17/12 registramos las pruebas locales y el relevo del despliegue. C5 incluye las capturas del panel durante el cambio y la vuelta. Los registros de integridad de C5 y de estado de C7 muestran la salida de las consultas de solo lectura y su hora. Los SVG contienen los PNG originales sin cambiar sus píxeles.

### C1 · Idempotencia

`python -m pytest -v app/src/04-Banco -k "claves_repetidas or repetido or misma_clave"`: 5 pruebas en verde.

<img width="900" alt="C1 idempotencia" src="https://github.com/user-attachments/assets/970ef049-8272-4f30-83e6-68e64c117da4" />

### C2 · Contrato

Nuestro comprobador (no es el `conformidad.py` del profesor), en la CI y en local contra el Banco en marcha, con `LIMITE_RPS=1000` como en la CI: **141 de 141** sobre las 12 rutas del contrato de esta rama. La [PR 128](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/128) incorporó analítica y alertas al contrato de `main`. La captura corresponde a la versión de 12 rutas. [Salida completa](https://github.com/user-attachments/files/36515642/c2-contrato.txt).

<img width="900" alt="C2 prueba del contrato en pytest" src="https://github.com/user-attachments/assets/9abbc40c-5a7c-4abe-90a9-17632888024d" />

<img width="700" alt="C2 salida del comprobador: 141 de 141" src="https://github.com/user-attachments/assets/fc7ee1f3-1f49-48f8-90ec-a164f0b47740" />

### C3 · Concurrencia

50 transferencias a la vez desde una cuenta con saldo para 10: pasan 10, el resto da 409 y el saldo queda en 0.

<img width="900" alt="C3 concurrencia" src="https://github.com/user-attachments/assets/88cf9518-5d27-418b-aa4d-f3a13c09361f" />

### C4 · Hacienda caída

En local, con Hacienda apuntando a un puerto sin nadie: los depósitos siguen dando 201, `/salud/listo` sigue en `listo` con el cortacircuitos de Hacienda `abierto`, y los eventos esperan en el outbox (`eventos_pendientes` en C8).

<img width="900" alt="C4 depósitos con Hacienda caída" src="https://github.com/user-attachments/assets/f8df8d71-a400-4925-9b6f-530d4e9e67ab" />

<img width="900" alt="C4 salud/listo con Hacienda abierto" src="https://github.com/user-attachments/assets/aa53e602-adeb-4d62-9b36-b2e39ad34e38" />

### C5 · Copia de seguridad

**Prueba controlada del 17/12 en las dos máquinas.** Detuvimos el banco de EVO y pausamos su renovación para que el supervisor no lo reabriese. La VM y el servicio de vigilancia siguieron encendidos. Tras parar las escrituras enviamos una copia final verificada. El cron del respaldo inició el servicio sin ejecutar una orden de activación manual. Una vez comprobado, reanudamos el coordinador de EVO. La devolución de la base y el reinicio del Banco los hizo el sistema.

| Hora de Madrid | Observación |
|---|---|
| 23:29:16 | La consulta pública llegó a nginx de EVO y devolvió 200. |
| 23:29:20 a 23:29:21 | Paramos el Banco. El respaldo confirmó la copia final a las 23:29:21. |
| 23:29:24 | Primera muestra 503 de la pasarela durante el relevo. |
| 23:32:02 y 23:32:18 | El cron inició el relevo y pasó a ACTIVE. Entre la parada y ACTIVE transcurrieron 178 s en esta prueba. |
| 23:32:19 y 23:32:24 | Primer 200 tras la pausa y primera muestra 200 identificada como Respaldo. |
| 23:32:36 | El log de nginx del respaldo confirmó el GET público de prueba. Sus dos réplicas estaban sanas y EVO tenía los contenedores parados. |
| 23:34:01 a 23:34:14 | El respaldo detuvo las escrituras, devolvió la base y la pasarela registró 200 en EVO a las 23:34:14. |
| 23:34:31 | El log de nginx de EVO confirmó el GET público de vuelta. El respaldo quedó en espera. |

Comparamos las seis tablas entre la copia de partida, la base anterior de EVO, la de vuelta y la seleccionada. Coincidieron los registros. Se conservaron las 7 cuentas externas y los 26 movimientos, con 10.202.000 céntimos tanto en saldos como en depósitos, cero negativos y cero eventos o avisos pendientes. En este relevo no se generaron movimientos nuevos.

[Ver las muestras de la pasarela cada 5 s, en UTC](evidencias/C5-sondas.json). Para obtener la hora de Madrid del 17/12 se suma una hora. Los porcentajes de las capturas describen este intervalo breve de prueba, separado de las cifras del 14 al 17.

![C5. La pasarela responde desde el respaldo](evidencias/C5-relevo.svg)

![C5. Vuelta a EVO por la misma URL](evidencias/C5-vuelta.svg)

Después del relevo, la copia de las 23:35:01 se recibió a las 23:36:01. Los dos hashes coinciden y SQLite respondió `ok` en los dos equipos.

![C5. Verificación de la copia en los dos equipos](evidencias/C5-integridad.svg)

### C6 · Límite 429

120 peticiones a la vez del mismo cliente: parte pasan (200) y el resto da 429 con `Retry-After: 1`.

<img width="900" alt="C6 respuestas 429" src="https://github.com/user-attachments/assets/b5322c70-1049-4a3c-8f33-8e3a379bf8e1" />

**Comprobación adicional del 17/12 en red Docker aislada.** Detuvimos una réplica entre dos lotes y recargamos nginx al cambiar el conjunto de réplicas. Con una transferencia de 100 céntimos por fase y un reintento por clave, obtuvimos tres transferencias aplicadas en total, 2.400 céntimos conservados y cero saldos negativos. [Salida del ensayo](evidencias/S10-nginx.txt).

**Ensayo concurrente del 18/12.** Con cuatro clientes y ocho transferencias por lote volvimos a obtener 502 y 504. La recarga por sí sola fue insuficiente. En la ejecución instrumentada, 32 de las 307 aperturas de transacción tardaron al menos 5 s, tanto como el plazo de lectura de nginx. También hubo bloqueos de SQLite. En [`s10.py`](s10.py) un único emisor por cola envía los mensajes fuera de la transacción y guarda los resultados por lotes. Mantenemos el plazo de nginx y los dos procesos de cada réplica.

| Última ejecución aislada | Réplicas sanas | Transferencias acumuladas | Eventos pendientes | Suma de saldos | Saldos negativos |
|---|---:|---:|---:|---:|---:|
| Primer lote | 2 | 8 | 17 | 2.400 céntimos | 0 |
| Con una réplica parada | 1 | 16 | 33 | 2.400 céntimos | 0 |
| Tras recuperarla | 2 | 24 | 49 | 2.400 céntimos | 0 |

La última ejecución dio 39 respuestas correctas, incluidas tres repeticiones con la clave original. Con Hacienda y Notificaciones inaccesibles, el depósito y las 24 transferencias dejaron 49 eventos para Hacienda. En las cinco ejecuciones corregidas hubo **0 errores 5xx en 192 peticiones**. Se detuvo una réplica entre lotes y se recargó nginx al cambiar las réplicas. [Resultados, límites y salida del ensayo](evidencias/S10-concurrente.txt). [Reproducción en una red interna](ensayo_s10.py).

**Despliegue del 18/12.** Comprobamos la integridad de la copia previa y comparamos sus huellas en los dos equipos. La actualización recreó ambas réplicas de EVO a la vez. A las 00:23:19, 00:23:21 y 00:23:23, hora de Madrid, las cuatro consultas de monitorización recibieron 502. Hubo 12 respuestas 502 en total. nginx no registró llamadas a `/v1/` en ese intervalo. [Las sondas de disponibilidad](evidencias/S10-despliegue.json) dieron 200 a las 00:23:17 y 00:23:25. No sabemos la duración exacta del corte. El respaldo siguió pasivo, las dos réplicas volvieron a estar sanas y el libro cuadró. Esta interrupción queda separada de las cinco pruebas aisladas.

**Carga anterior del 12/12.** Con 32 hilos, de 600 intentos hubo 467 respuestas 201, 132 conflictos 409 y un 504 cuyo pago sí se confirmó. La auditoría registró 468 transferencias. El cliente reintentó 332 respuestas 429 intermedias. Se conservaron los 60.000 céntimos. En la prueba con Hacienda caída se abrió el cortacircuitos y las transferencias siguieron, con un máximo medido de 202 ms.

### C7 · Arranque y salud

A las 23:39 del 17/12, las dos réplicas de EVO estaban sanas, nginx en marcha y la consulta pública devolvió 200.

![C7. Salud de las dos réplicas tras el relevo](evidencias/C7-salud.svg)

### C8 · Métricas y alerta

[Resumen](https://banco-evo.tailc3d68f.ts.net/panel/) abre el libro del servidor activo en modo de solo lectura. Muestra los saldos agregados, el cuadre y hasta 100 movimientos con fecha, tipo e importe. Omite titulares, cuentas individuales e identificadores. Si la lectura deja de ser válida, retira los importes. [Relevos](https://banco-evo.tailc3d68f.ts.net/panel/#relevos) muestra qué equipo respondió y con qué código. [Código y límites del panel](panel/README.md).

**Peticiones HTTP** cuenta lo atendido por el proceso que respondió a `/metricas` desde su arranque. Incluye las sondas. **Desglose** mide los últimos 60 segundos completos de nginx entre todas las réplicas. El 18/12, de 00:31:21 a 00:32:21 en Madrid, hubo 129 accesos. El registro de nginx confirmó 30 rondas de cuatro consultas etiquetadas por el panel y otras 9 comprobaciones de salud. No hubo lecturas ni escrituras en `/v1/`. Docker comprueba las réplicas directamente, fuera de nginx.

`/metricas` con peticiones, errores, p50, p99 y eventos pendientes.


<img width="2559" height="1439" alt="image" src="https://github.com/user-attachments/assets/a1d80623-2c49-4bf4-bc7b-fa94b767c701" />


La alerta saltando en el registro JSON (en local, con el límite del outbox a 0 y sin Hacienda):

<img width="1680" height="359" alt="Captura de pantalla 2026-12-17 204535" src="https://github.com/user-attachments/assets/60d1ba6d-fb58-4971-a89a-ae2b0f848401" />


### C9 · CI

Las ejecuciones de la rama `e04/cuentas-transferencias` en GitHub Actions, en verde.

<img width="900" alt="C9 CI en verde" src="https://github.com/user-attachments/assets/543d32fa-d2d2-4b30-8d75-db075c8fc64f" />

### C10 · Analítica

`GET /v1/analitica` con `"cuadra": true`.

<img width="900" alt="C10 analítica" src="https://github.com/user-attachments/assets/51a1c431-51f2-46bd-b4a2-51149833309a" />
