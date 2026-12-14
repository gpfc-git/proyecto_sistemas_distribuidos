# Evidencias · Pareja P03 · Pasarela de pagos

One row per milestone. Each piece of evidence must open: a commit, a passing test, a screenshot or a short video.
Tags carry our prefix: `e03-hito-...`. Owner = who fills the row.

| Hito | Sesión | Owner | Qué hemos hecho | Commit / etiqueta | Prueba | Captura |
|---|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | Pablo + Gonzalo | | `e03-hito-idempotencia` | `tests/e03/test_e03_api.py`, `tests/e03/test_e03_saga.py` | |
| API según el contrato OpenAPI | S3, S4, S7 | Gonzalo | | | `conformidad.py` | |
| Concurrencia sin carreras | S5, S6 | Pablo | Each process runs one saga worker. It claims payments in batches inside one `BEGIN IMMEDIATE` transaction (lease: owner + expiry), one payment at a time so the lease covers one Banco call, so two workers never take the same payment, and a dead worker's payments are picked up once its lease expires (`saga/motor.py`: `reclamar_lote`, `arrancar_worker`). | branch `e03/worker-leases` | `test_lease_dos_workers_no_cogen_el_mismo` (4 real threads started together, 30 payments, no payment claimed twice; checked by hand: without the transaction, plus a 10 ms pause to widen the race, it failed 3 of 3 runs), `test_lease_caducado_lo_recoge_otro` | |
| Eventos con outbox, sin perder ni duplicar | S8 | Pablo | | | `test_eventos_en_el_outbox` | |
| Datos: réplica o decisión CAP justificada | S9 | Gonzalo | CP with one SQLite file plus a backup, not a replica (DESIGN.md, D8). The `respaldo` container takes a consistent copy (`sqlite3` `backup()`, safe with WAL and both replicas writing) every 5 min into the `copias` volume, checks it, and keeps 2 h (24 copies; more could fill the disk). `docker compose ps` shows it `healthy` only if the newest copy is under 15 min old. Restore is one command and keeps the old database as `.antes-<UTC>`. Tested locally: 3 payments, copy, `servicio.db` deleted, restored, and `/v1/auditoria` identical before and after. | branch `e03/g6-respaldo` | `tests/e03/test_e03_respaldo.py` (copy while another thread writes, keep last N, restore keeps the old database, restore after losing it, restore failing halfway leaves the database untouched, missing database is not created, foreign copy refused) | |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | Gonzalo | | | | |
| Arranque con una orden, salud y reinicio | S11 | Gonzalo | | | `tests/e03/test_e03_arranque.py` | |
| Analítica o cómputo por lotes | S12 | Gonzalo | `GET /v1/analitica/pagos` (inspector only): per day (UTC, day of creation) the number of payments and the amount for each state, and the seconds from creation to the final state (mean and max, `completado` and `rechazado` only, without failed refunds: they rewrite `actualizado` later). Two `GROUP BY` queries over `pagos` in one read transaction, so both see the same data, computed on each call (`api/informes.py`: `analitica`). Tested locally: a citizen gets 403, the inspector gets the days, newest first. | PR #88 | `test_analitica_por_dia` (403 for citizen and service; two fixed past days with every state; refunds and a failed refund left out of the time; checked by hand: without the failed-refund filter it fails) | |
| Métricas, registros y alertas | R4 | Gonzalo | | | | |
| CI en verde y prueba de caos propia | R5 | Pablo | | | `tests/e03/test_e03_caos.py` | |

## Ensayo del 11 de diciembre

| Qué nos hizo el profesor | Qué vimos en el panel | Qué falló | Qué cambiamos (commit) |
|---|---|---|---|
| | | | |

## Ventana sin aviso

| Qué nos hizo el profesor | Qué vimos en el panel | Qué falló | Qué cambiamos (commit) |
|---|---|---|---|
| | | | |

## Día 18

Línea de tiempo del ataque, con capturas de nuestro panel.
