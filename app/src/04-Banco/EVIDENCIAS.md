# Evidencias · Pareja P04 (equipo 04) · Banco

[![ci](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml)

Una fila por hito. **Hecho**: está en el código y probado. **Parcial**: falta lo que se indica. **Pendiente**: sin hacer.

Las pruebas se pasan desde la raíz con `python -m pytest -q app/src/04-Banco` (36 pruebas). Lo que pone «en la máquina» se probó en el despliegue del Banco, con 2 réplicas detrás de nginx.

| Hito | Sesión | Estado | Qué hemos hecho | Commit | Prueba | Captura |
|---|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | Hecho | Todos los POST exigen `Idempotency-Key`. La misma clave con el mismo cuerpo devuelve la misma respuesta y mueve el dinero una sola vez; con otro cuerpo, 409. Las llamadas a otros servicios tienen un plazo de 2 s y los avisos se reintentan con la misma clave y el mismo cuerpo. | `4f9ae3d`, `1bf234e`, `55065a2`, `021eff1` | [`test_dominio.py`](test_dominio.py): `test_claves_repetidas`, `test_cargo_repetido_cobra_una_vez`, `test_abono_repetido_abona_una_vez`, `test_misma_clave_otro_cuerpo_409_en_todos_los_post` | Pendiente (C1) |
| API según el contrato OpenAPI | S3, S4, S7 | Parcial | Las 6 rutas de la ficha con sus permisos: la cuenta solo la ven su titular y el inspector, y los cargos y abonos solo los pide Pagos. No hay estado en memoria: todo se lee de la base. Un comprobador nuestro prueba cada ruta contra el contrato oficial, en local y en la CI: 141 de 141. Encontró que aceptábamos `Idempotency-Key` de más de 100 caracteres y lo corregimos. Falta la salida de `conformidad.py` del profesor. | `4f9ae3d`, `8676996`, `5e98aa9`, `12b11c1`, `e59a06e`, `a70f847`, `d6bf5be` | [`test_contrato_banco.py`](test_contrato_banco.py): `test_el_banco_cumple_su_contrato`; [`test_dominio.py`](test_dominio.py): `test_rutas_del_banco_declaradas`, `test_consulta_permisos`, `test_cargo_solo_pagos_y_cuentas_validas` | Pendiente (C2) |
| Concurrencia sin carreras | S5, S6 | Hecho | Cada movimiento va en un `BEGIN IMMEDIATE` y descuenta con `UPDATE … WHERE saldo_cent >= ?`; además la tabla no admite saldos negativos. En la máquina (12/12): 30 rondas de dos transferencias a la vez con saldo para una, siempre un 201 y un 409. | `12b11c1`, `4b3ca57` | [`test_dominio.py`](test_dominio.py): `test_concurrencia_50_transferencias_saldo_para_10` (50 a la vez: 10 pasan, 40 dan 409 y el saldo queda en 0) | Pendiente (C3) |
| Eventos con outbox, sin perder ni duplicar | S8 | Hecho | `movimiento.registrado` se guarda en el outbox en la misma transacción que el movimiento. Un evento puede enviarse más de una vez, siempre con el mismo id, y Hacienda descarta los repetidos. En la máquina (12/12), con Hacienda caída: 10 transferencias con 201 y 21 eventos en espera; al volver, 0 pendientes en 44 s. Con la ciudad real (17/12): 37 de 37 eventos y 37 de 37 avisos enviados. | `e0fede6`, `7656d16` | [`test_dominio.py`](test_dominio.py): `test_deposito_avisa_a_hacienda`, `test_transferencia_guarda_un_aviso_por_titular`, `test_avisos_se_envian_y_se_reintentan_con_la_misma_clave` | Pendiente (C4) |
| Datos: réplica o decisión CAP justificada | S9 | Hecho | Ver [Decisión CAP y copia de seguridad](#decisión-cap-y-copia-de-seguridad). | — (operación, fuera del repo) | Ensayo del 13/12 en la máquina con datos de prueba: copia, caída, activación del respaldo y vuelta | Pendiente (C5) |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | Parcial | 2 réplicas tras nginx. En la máquina (12/12): 600 transferencias con 32 hilos, con 332 respuestas 429 reintentadas, y el dinero siguió cuadrando (60000 = 60000). Con Hacienda caída, el cortacircuitos se abrió y las transferencias siguieron (máximo 202 ms). Al matar una réplica con transferencias en marcha, el cliente repite la petición en la otra y no se pierde ninguna (en local, sin nginx). Falta repetirlo en la máquina, detrás de nginx. | `e0fede6`, `7656d16`, `8f38952` y la plantilla común | Carga y caída de Hacienda, 12/12. [`test_caos.py`](test_caos.py) | Pendiente (C6) |
| Arranque con una orden, salud y reinicio | S11 | Hecho | `docker compose up -d --build`. El 17/12, las 2 réplicas llevaban 42 horas en marcha y sanas. Tras cada reinicio de la máquina, el Banco volvió solo. | [`compose.banco.yaml`](compose.banco.yaml) | `docker compose ps` | Pendiente (C7) |
| Analítica o cómputo por lotes | S12 | Hecho | `GET /v1/analitica` (rol inspector): movimientos e importe medio por tipo, volumen de las últimas 24 horas con actividad y las 5 cuentas con más movimientos. Además recalcula el saldo de cada cuenta sumando sus movimientos y señala las que no cuadran. Es una ruta nueva y solo lee. | `cc0ed11` | [`test_analitica.py`](test_analitica.py): `test_resumen_de_los_movimientos`, `test_detecta_un_saldo_que_no_sale_de_los_movimientos` | Pendiente (C10) |
| Métricas, registros y alertas | R4 | Hecho | `/metricas` (17/12, una de las réplicas: 21060 peticiones, 0 errores 5xx, p99 de 3,4 ms) y registros JSON con `id_peticion`. **Alerta:** un hilo del Banco revisa cada 10 s tres reglas: más de 50 eventos sin entregar a Hacienda en el outbox, dinero descuadrado y saldos negativos. Al saltar escribe una línea `ALERTA …` de nivel ERROR en el registro JSON y otra `alerta resuelta …` al terminar, solo al cambiar de estado. `GET /v1/alertas` (inspector) enseña las activas. Lee todo en una sola transacción: sin ella, un depósito entre dos consultas daba falsas alarmas con carga (18 de 2016); con ella, 0. Con 2 réplicas × 2 procesos la misma alerta puede salir hasta 4 veces. En local, con el límite a 0, un depósito sin Hacienda la hace saltar en menos de 10 s. | `f216d99`, `33b13c8` | [`test_dominio.py`](test_dominio.py): `test_alerta_outbox_salta_y_se_apaga`, `test_alerta_dinero_descuadrado`, `test_alerta_no_da_falsas_alarmas_con_depositos_en_marcha`, `test_al_arrancar_se_lanzan_avisos_y_alertas` | [`r4-alerta-log.png`](evidencias/r4-alerta-log.png) · `/metricas` pendiente (C8) |
| CI en verde y prueba de caos propia | R5 | Hecho | La CI pasa las pruebas y construye la imagen en cada push ([rama, 12/12](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/49012931288)). Caos propio, también en la CI: dos réplicas reales, 80 transferencias con 8 hilos, Hacienda y Notificaciones caídas, y matamos una réplica a mitad. Las 80 acaban en 201, el dinero cuadra, los 161 eventos esperan en el outbox y la réplica vuelve con los mismos datos. | `8f38952` | [`test_caos.py`](test_caos.py): `test_matar_una_replica_en_plena_carga_no_descuadra_el_dinero` | Pendiente (C9) |

## Integridad

| Invariante | Cómo se protege | Comprobado |
|---|---|---|
| Ningún saldo negativo | `UPDATE … WHERE saldo_cent >= ?` y `CHECK (saldo_cent >= 0)` | 17/12: 0 cuentas en negativo |
| Suma de saldos = total depositado | El cargo pasa el dinero a una cuenta puente y el abono lo saca de ella. Un abono sin cargo previo da 409 | 17/12: 10202000 = 10202000 céntimos. `test_auditoria_cuadra_con_cargos_y_abonos` |
| Una petición repetida mueve el dinero una vez | `Idempotency-Key` guardada en la misma transacción | Pruebas de S2 y S7 |

## Decisión CAP y copia de seguridad

**Elegimos consistencia.** Es un banco: preferimos responder 503 a dar un saldo equivocado. Las dos réplicas comparten una sola base SQLite (WAL), que es la única que escribe.

- **Copia:** cada 5 minutos, con `.backup` y `PRAGMA integrity_check` antes de sustituir la anterior.
- **Si se pierde la base:** se restaura la última copia y se pierden como mucho los movimientos de los últimos 5 minutos.
- **Ensayado el 13/12 con datos de prueba:** tras restaurar, el saldo fue el esperado y solo faltaba lo posterior a la copia.
- **Límite actual:** la copia está en la misma máquina que el Banco. Falta activar el respaldo en la segunda máquina.

## Ensayo del 11 de diciembre

El 11/12 el profesor repasó con nosotros, en clase, el estado del Banco. Fue una revisión rápida y con muchos temas a la vez, así que no tomamos notas detalladas ni guardamos un informe de la sonda de ese día. Le enseñamos la estructura del proyecto, la idempotencia, los acuerdos con los otros grupos ([`ACUERDOS.md`](ACUERDOS.md)) y nuestro plan por sprints ([`PE3_Sprints.md`](PE3_Sprints.md)). Lo miró por encima, nos dijo que íbamos por buen camino y nos resolvió dudas. Nos sirvió sobre todo para enfocar lo que quedaba.

| Qué nos hizo el profesor | Qué vimos | Qué faltaba | Qué cambiamos (commit) |
|---|---|---|---|
| Revisión del proyecto y del plan por sprints, con preguntas y resolución de dudas | Íbamos según el plan y las pruebas pasaban | Algunas tareas del sprint sin cerrar ni subir | Al acabar la clase cerramos lo pendiente del sprint y lo subimos: idempotencia en todos los POST de dinero (`021eff1`), abonos emparejados por `pago` (`55065a2`), avisos por Notificaciones (`7656d16`) y el plan al día (`484898f`) |
## Servicio en marcha, del 14 al 17 de diciembre

Medido con **nuestro** vigilante, una vez por minuto y por la URL pública. No son los números de la sonda del profesor.

Del 14/12 a las 9:00 al 17/12 a las 18:21: **98,12 %** de los minutos bien (4790 de 4882), p50 de 303 ms y p95 de 1210 ms. El dinero cuadró siempre.

| Cuándo | Qué pasó | Qué hicimos |
|---|---|---|
| 14/12, 17:55 a 18:16 | Corte de luz y reinicio de la máquina | El Banco volvió solo, con la base íntegra y sin eventos pendientes |
| 14/12, 18:42 a 21:41 | Cortes de red a ratos. El Banco seguía funcionando por dentro | Volvió solo en cada corte |
| 15/12, 23:55 a 16/12, 00:05 | Reinicio de la máquina | El Banco volvió solo |

## Día 18

Línea de tiempo del ataque, con capturas de nuestro panel. _Por rellenar._

## Capturas que faltan

| Captura | Qué tiene que verse |
|---|---|
| C1 | La prueba de idempotencia en verde, o la misma petición dos veces con la misma respuesta |

<img width="1671" height="376" alt="Captura de pantalla 2026-12-17 200047" src="https://github.com/user-attachments/assets/970ef049-8272-4f30-83e6-68e64c117da4" />


| C2 | La salida de `conformidad.py` |

[c2-contrato.txt](https://github.com/user-attachments/files/36515642/c2-contrato.txt)
<img width="1674" height="306" alt="Captura de pantalla 2026-12-17 200156" src="https://github.com/user-attachments/assets/9abbc40c-5a7c-4abe-90a9-17632888024d" />
<img width="1457" height="1271" alt="Captura de pantalla 2026-12-17 200749" src="https://github.com/user-attachments/assets/fc7ee1f3-1f49-48f8-90ec-a164f0b47740" />

  OK   GET /salud/vivo            responde: 200
  OK   GET /salud/listo           responde: 200
  OK   GET /info                  responde: 200
  OK   GET /info                  campos
  OK   GET /metricas              responde: 200
  OK   GET /metricas              campos
  OK   GET /v1/auditoria          ciudadano: 403
  OK   GET /v1/auditoria          inspector: 200
  OK   GET /v1/auditoria          campos
  OK   POST /v1/eventos           evento nuevo: 200
  OK   POST /v1/eventos           evento repetido: 200
  OK   GET /v1/auditoria          sin token: 401
  OK   GET /v1/auditoria          token falso: 401
  OK   POST /v1/eventos           sin token: 401
  OK   POST /v1/eventos           token falso: 401
  OK   POST /v1/cuentas           sin token: 401
  OK   POST /v1/cuentas           token falso: 401
  OK   GET /v1/cuentas/{iban}     sin token: 401
  OK   GET /v1/cuentas/{iban}     token falso: 401
  OK   POST /v1/depositos         sin token: 401
  OK   POST /v1/depositos         token falso: 401
  OK   POST /v1/transferencias    sin token: 401
  OK   POST /v1/transferencias    token falso: 401
  OK   POST /v1/cargos            sin token: 401
  OK   POST /v1/cargos            token falso: 401
  OK   POST /v1/abonos            sin token: 401
  OK   POST /v1/abonos            token falso: 401
  OK   GET /v1/cuentas/{iban}     titular: 200
  OK   GET /v1/cuentas/{iban}     campos
  OK   GET /v1/cuentas/{iban}     inspector: 200
  OK   GET /v1/cuentas/{iban}     cuenta de otro: 403
  OK   GET /v1/cuentas/{iban}     no existe: 404
  OK   POST /v1/cuentas           correcta: 201
  OK   POST /v1/cuentas           repetida con la misma clave: 201
  OK   POST /v1/cuentas           la repetida devuelve la misma respuesta
  OK   POST /v1/cuentas           misma clave, otro cuerpo: 409
  OK   POST /v1/cuentas           sin Idempotency-Key: 400
  OK   POST /v1/cuentas           Idempotency-Key de 101 caracteres: 400
  OK   POST /v1/cuentas           quien no puede: 403
  OK   POST /v1/cuentas           JSON roto: 400
  OK   POST /v1/cuentas           cuerpo de m├ís de 64 KB: 413
  OK   POST /v1/cuentas           campo de m├ís: 400
  OK   POST /v1/cuentas           sin titular: 400
  OK   POST /v1/cuentas           titular = '': 400
  OK   POST /v1/cuentas           titular de 201 caracteres: 400
  OK   POST /v1/cuentas           titular = 7: 400
  OK   POST /v1/depositos         correcta: 201
  OK   POST /v1/depositos         repetida con la misma clave: 201
  OK   POST /v1/depositos         la repetida devuelve la misma respuesta
  OK   POST /v1/depositos         misma clave, otro cuerpo: 409
  OK   POST /v1/depositos         sin Idempotency-Key: 400
  OK   POST /v1/depositos         Idempotency-Key de 101 caracteres: 400
  OK   POST /v1/depositos         quien no puede: 403
  OK   POST /v1/depositos         JSON roto: 400
  OK   POST /v1/depositos         cuerpo de m├ís de 64 KB: 413
  OK   POST /v1/depositos         campo de m├ís: 400
  OK   POST /v1/depositos         sin iban: 400
  OK   POST /v1/depositos         sin importe_cent: 400
  OK   POST /v1/depositos         iban = '': 400
  OK   POST /v1/depositos         iban de 201 caracteres: 400
  OK   POST /v1/depositos         iban = 7: 400
  OK   POST /v1/depositos         importe_cent = -1: 400
  OK   POST /v1/depositos         importe_cent = 1.5: 400
  OK   POST /v1/depositos         importe_cent = '100': 400
  OK   POST /v1/depositos         importe_cent = 100000001: 400
  OK   POST /v1/depositos         cuenta que no existe: 404
  OK   POST /v1/transferencias    correcta: 201
  OK   POST /v1/transferencias    repetida con la misma clave: 201
  OK   POST /v1/transferencias    la repetida devuelve la misma respuesta
  OK   POST /v1/transferencias    misma clave, otro cuerpo: 409
  OK   POST /v1/transferencias    sin Idempotency-Key: 400
  OK   POST /v1/transferencias    Idempotency-Key de 101 caracteres: 400
  OK   POST /v1/transferencias    quien no puede: 403
  OK   POST /v1/transferencias    JSON roto: 400
  OK   POST /v1/transferencias    cuerpo de m├ís de 64 KB: 413
  OK   POST /v1/transferencias    campo de m├ís: 400
  OK   POST /v1/transferencias    sin origen: 400
  OK   POST /v1/transferencias    sin destino: 400
  OK   POST /v1/transferencias    sin importe_cent: 400
  OK   POST /v1/transferencias    origen = '': 400
  OK   POST /v1/transferencias    origen de 201 caracteres: 400
  OK   POST /v1/transferencias    origen = 7: 400
  OK   POST /v1/transferencias    destino = '': 400
  OK   POST /v1/transferencias    destino de 201 caracteres: 400
  OK   POST /v1/transferencias    destino = 7: 400
  OK   POST /v1/transferencias    importe_cent = -1: 400
  OK   POST /v1/transferencias    importe_cent = 1.5: 400
  OK   POST /v1/transferencias    importe_cent = '100': 400
  OK   POST /v1/transferencias    importe_cent = 100000001: 400
  OK   POST /v1/transferencias    cuenta que no existe: 404
  OK   POST /v1/cargos            correcta: 201
  OK   POST /v1/cargos            repetida con la misma clave: 201
  OK   POST /v1/cargos            la repetida devuelve la misma respuesta
  OK   POST /v1/cargos            misma clave, otro cuerpo: 409
  OK   POST /v1/cargos            sin Idempotency-Key: 400
  OK   POST /v1/cargos            Idempotency-Key de 101 caracteres: 400
  OK   POST /v1/cargos            quien no puede: 403
  OK   POST /v1/cargos            JSON roto: 400
  OK   POST /v1/cargos            cuerpo de m├ís de 64 KB: 413
  OK   POST /v1/cargos            campo de m├ís: 400
  OK   POST /v1/cargos            sin iban: 400
  OK   POST /v1/cargos            sin importe_cent: 400
  OK   POST /v1/cargos            sin pago: 400
  OK   POST /v1/cargos            iban = '': 400
  OK   POST /v1/cargos            iban de 201 caracteres: 400
  OK   POST /v1/cargos            iban = 7: 400
  OK   POST /v1/cargos            importe_cent = -1: 400
  OK   POST /v1/cargos            importe_cent = 1.5: 400
  OK   POST /v1/cargos            importe_cent = '100': 400
  OK   POST /v1/cargos            importe_cent = 100000001: 400
  OK   POST /v1/cargos            pago = '': 400
  OK   POST /v1/cargos            pago de 201 caracteres: 400
  OK   POST /v1/cargos            pago = 7: 400
  OK   POST /v1/cargos            cuenta que no existe: 404
  OK   POST /v1/abonos            correcta: 201
  OK   POST /v1/abonos            repetida con la misma clave: 201
  OK   POST /v1/abonos            la repetida devuelve la misma respuesta
  OK   POST /v1/abonos            misma clave, otro cuerpo: 409
  OK   POST /v1/abonos            sin Idempotency-Key: 400
  OK   POST /v1/abonos            Idempotency-Key de 101 caracteres: 400
  OK   POST /v1/abonos            quien no puede: 403
  OK   POST /v1/abonos            JSON roto: 400
  OK   POST /v1/abonos            cuerpo de m├ís de 64 KB: 413
  OK   POST /v1/abonos            campo de m├ís: 400
  OK   POST /v1/abonos            sin iban: 400
  OK   POST /v1/abonos            sin importe_cent: 400
  OK   POST /v1/abonos            sin pago: 400
  OK   POST /v1/abonos            iban = '': 400
  OK   POST /v1/abonos            iban de 201 caracteres: 400
  OK   POST /v1/abonos            iban = 7: 400
  OK   POST /v1/abonos            importe_cent = -1: 400
  OK   POST /v1/abonos            importe_cent = 1.5: 400
  OK   POST /v1/abonos            importe_cent = '100': 400
  OK   POST /v1/abonos            importe_cent = 100000001: 400
  OK   POST /v1/abonos            pago = '': 400
  OK   POST /v1/abonos            pago de 201 caracteres: 400
  OK   POST /v1/abonos            pago = 7: 400
  OK   POST /v1/abonos            cuenta que no existe: 404
  OK   POST /v1/transferencias    sin saldo: 409
  OK   POST /v1/cargos            sin saldo: 409
  OK   GET /v1/auditoria          al acabar, el dinero cuadra

141 de 141 comprobaciones bien



| C3 | `python -m pytest -q app/src/04-Banco -k concurrencia` |

<img width="1670" height="323" alt="Captura de pantalla 2026-12-17 201106" src="https://github.com/user-attachments/assets/88cf9518-5d27-418b-aa4d-f3a13c09361f" />



| C4 | `eventos_pendientes` en `/metricas`: sube con Hacienda caída y vuelve a 0 |

<img width="1681" height="241" alt="Captura de pantalla 2026-12-17 201335" src="https://github.com/user-attachments/assets/f8df8d71-a400-4925-9b6f-530d4e9e67ab" />
<img width="2559" height="1406" alt="Captura de pantalla 2026-12-17 201306" src="https://github.com/user-attachments/assets/aa53e602-adeb-4d62-9b36-b2e39ad34e38" />


| C5 | Fecha de la última copia e `integrity_check` con `ok` |


| C6 | Respuestas 429 y el cortacircuitos abierto en `/salud/listo` |

<img width="1671" height="153" alt="Captura de pantalla 2026-12-17 201456" src="https://github.com/user-attachments/assets/b5322c70-1049-4a3c-8f33-8e3a379bf8e1" />

| C7 | `docker compose ps` con las dos réplicas `healthy` |
| C8 | `/metricas` y una línea de registro en JSON |

<img width="2559" height="1439" alt="Captura de pantalla 2026-12-17 201414" src="https://github.com/user-attachments/assets/ce5f9902-e009-43a0-87e0-af6bcc5f7789" />


| C9 | La CI en verde en la PR |

<img width="2559" height="1439" alt="Captura de pantalla 2026-12-17 201730" src="https://github.com/user-attachments/assets/543d32fa-d2d2-4b30-8d75-db075c8fc64f" />

| C10 | La respuesta de `GET /v1/analitica` con `cuadra: true` |

<img width="1672" height="545" alt="Captura de pantalla 2026-12-17 201531" src="https://github.com/user-attachments/assets/51a1c431-51f2-46bd-b4a2-51149833309a" />

