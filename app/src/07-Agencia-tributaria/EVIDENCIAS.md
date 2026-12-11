# Evidencias · Pareja P05 (equipo 07) · Agencia Tributaria

Una fila por hito. Cada evidencia tiene que poder abrirse: un commit, una prueba que pasa, una captura o un vídeo corto.

| Hito | Sesión | Qué hemos hecho | Commit / etiqueta | Prueba | Captura |
|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | | | | |
| API según el contrato OpenAPI | S3, S4, S7 | | | | |
| Concurrencia sin carreras | S5, S6 | | | | |
| Eventos con outbox, sin perder ni duplicar | S8 | `cola.py` guarda `declaracion.resuelta` en la tabla de eventos dentro de la misma transacción que resuelve la declaración: o se guardan las dos cosas o ninguna. Si Notificaciones está caído, el evento se reenvía luego y llega una sola vez. | `b4ee812`, `c473495` | `tests/test_e07_cola_cobro.py::test_declaracion_resuelta_va_al_outbox_una_vez`, `::test_evento_entregado_tras_caida_de_notificaciones` | `capturas/s8_outbox.png` |
| Datos: réplica o decisión CAP justificada | S9 | | | | |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | Modo degradado: si Pagos no responde, la declaración se resuelve igual y el cobro queda pendiente. Se reintenta con espera exponencial (hasta 300 s) y la misma clave de idempotencia. Cada réplica reserva sus cobros 180 s para que la otra no los coja. Un 409 (sin saldo) deja el cobro rechazado; el resto de 4xx se reintenta. Tras un 401 se pide otro token de servicio. | `c26ce65`, `af3a2bc`, `c456623`, `2632aad` | `tests/test_e07_cola_cobro.py::test_pagos_caido_deja_el_cobro_pendiente`, `::test_reintento_con_la_misma_clave_no_cobra_dos_veces`, `::test_sin_saldo_queda_rechazado`, `::test_otro_4xx_no_deja_el_cobro_rechazado`, `::test_dos_replicas_no_cobran_la_misma`, `::test_pagos_con_token_caducado_se_reintenta` | `capturas/s10_pagos_caido.png` |
| Arranque con una orden, salud y reinicio | S11 | | | | |
| Analítica o cómputo por lotes | S12 | | | | |
| Métricas, registros y alertas | R4 | `/metricas` da las RED (peticiones, errores_5xx, p50_ms, p99_ms) y los registros salen en JSON. Alerta propia en `alerta.py`: salta con 10 o más cobros que han fallado 3 veces contra Pagos y se apaga cuando vuelven a salir. Solo escribe en el registro al cambiar. Se consulta en `GET /v1/alertas` con rol inspector. | `ecf85cf`, `2d4af43` | `tests/test_e07_cola_cobro.py::test_alerta_salta_con_pagos_caido_y_se_apaga_al_volver`, `::test_un_fallo_suelto_en_el_pico_no_dispara_la_alerta`, `::test_alertas_sin_ser_inspector_no_se_ven` | `capturas/r4_alerta.png` |
| CI en verde y prueba de caos propia | R5 | La CI pasa pytest y `docker build` en cada push ([verde en `e35d588`](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/runs/48804031231)). Prueba de caos `caos_pagos.py`: mete 100 declaraciones, tira Pagos a mitad, espera a que salte la alerta, levanta Pagos y comprueba que se cobran las 100 una sola vez. | `4636774`, `3f03943` | `tests/test_e07_caos.py` | `capturas/r5_ci.png`, `capturas/r5_caos.png` |

## Ensayo del 11 de diciembre

| Qué nos hizo el profesor | Qué vimos en el panel | Qué falló | Qué cambiamos (commit) |
|---|---|---|---|
| | | | |

## Día 18

Línea de tiempo del ataque, con capturas de nuestro panel.
