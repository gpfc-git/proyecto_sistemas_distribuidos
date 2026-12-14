# Evidencias · Pareja P03 · Pasarela de pagos

One row per milestone. Each piece of evidence must open: a commit, a passing test, a screenshot or a short video.
Tags carry our prefix: `e03-hito-...`. Owner = who fills the row.

| Hito | Sesión | Owner | Qué hemos hecho | Commit / etiqueta | Prueba | Captura |
|---|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | Pablo + Gonzalo | | `e03-hito-idempotencia` | `tests/e03/test_e03_api.py`, `tests/e03/test_e03_saga.py` | |
| API según el contrato OpenAPI | S3, S4, S7 | Gonzalo | | | `conformidad.py` | |
| Concurrencia sin carreras | S5, S6 | Pablo | Each process runs one saga worker. It claims payments in batches inside one `BEGIN IMMEDIATE` transaction (lease: owner + expiry), one payment at a time so the lease covers one Banco call, so two workers never take the same payment, and a dead worker's payments are picked up once its lease expires (`saga/motor.py`: `reclamar_lote`, `arrancar_worker`). | branch `e03/worker-leases` | `test_lease_dos_workers_no_cogen_el_mismo` (4 real threads started together, 30 payments, no payment claimed twice; checked by hand: without the transaction, plus a 10 ms pause to widen the race, it failed 3 of 3 runs), `test_lease_caducado_lo_recoge_otro` | |
| Eventos con outbox, sin perder ni duplicar | S8 | Pablo | Every new final state (`pago.completado`, `pago.rechazado`, `pago.reembolsado`) goes into the template's outbox in the same transaction as the state change (`saga/avisos.py`), addressed to Notificaciones; the outbox thread resends until it gets a 2xx. | branch `e03/eventos` | `test_eventos_en_el_outbox` | TODO: stop Notificaciones (or point `URL_NOTIFICACIONES` at nothing), complete a payment, screenshot `eventos_pendientes` in `/metricas` rising, bring it back, screenshot it dropping to 0 |
| Datos: réplica o decisión CAP justificada | S9 | Gonzalo | CP with one SQLite file plus a backup, not a replica (DESIGN.md, D8). The `respaldo` container takes a consistent copy (`sqlite3` `backup()`, safe with WAL and both replicas writing) every 5 min into the `copias` volume, checks it, and keeps 2 h (24 copies; more could fill the disk). `docker compose ps` shows it `healthy` only if the newest copy is under 15 min old. Restore is one command and keeps the old database as `.antes-<UTC>`. Tested locally: 3 payments, copy, `servicio.db` deleted, restored, and `/v1/auditoria` identical before and after. | branch `e03/g6-respaldo` | `tests/e03/test_e03_respaldo.py` (copy while another thread writes, keep last N, restore keeps the old database, restore after losing it, restore failing halfway leaves the database untouched, a lost database is never copied over the good copies, a damaged copy doesn't stop new ones, restoring an older copy on purpose, missing database is not created, foreign copy refused) | |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | Gonzalo | Measured with our own load test on a laptop, against a fake Banco (DESIGN.md, D16). **Load:** 5 to 40 req/s without failures, p99 from 104 to 760 ms. **Replicas:** one of the two stopped, then killed, at 20 req/s: no failures. **429:** our `nginx.conf` limits each client to 20 req/s and each IP to 50, in JSON and always with `Retry-After`; one client at 40 req/s got 380 of 800 as 429, and `/salud/listo` stayed at 200 throughout. **Circuit breaker and degraded mode:** with the Banco frozen for 60 s every POST still got 201, the circuit opened, 300 payments waited as `pendiente` and all ended `completado`. After every run the amounts charged, paid out and audited matched to the cent. **Weak point found:** one POST of 3183 got a 503 because SQLite takes one writer at a time; it had been stored, and repeating it with the same key charged it once. | PR #96 | `ops/carga.py` (README.md, "Load test"), `tests/e03/test_e03_carga.py`, `test_lb_monta_nuestro_nginx`, `test_modo_carga_no_sale_hacia_otros_equipos` | |
| Arranque con una orden, salud y reinicio | S11 | Gonzalo | | | `tests/e03/test_e03_arranque.py` | |
| Analítica o cómputo por lotes | S12 | Gonzalo | `GET /v1/analitica/pagos` (inspector only): per day (UTC, day of creation) the number of payments and the amount for each state, and the seconds from creation to the final state (mean and max, `completado` and `rechazado` only, without failed refunds: they rewrite `actualizado` later). Two `GROUP BY` queries over `pagos` in one read transaction, so both see the same data, computed on each call (`api/informes.py`: `analitica`). Tested locally: a citizen gets 403, the inspector gets the days, newest first. | PR #88 | `test_analitica_por_dia` (403 for citizen and service; two fixed past days with every state; refunds and a failed refund left out of the time; checked by hand: without the failed-refund filter it fails) | |
| Métricas, registros y alertas | R4 | Gonzalo | Metrics: the template's `/metricas` (requests, 5xx, p50/p99, pending events). Logs: JSON with `id_peticion`, passed on to the Banco as `X-Request-Id`. Alert: the `alerta` container checks every 15 s and logs `"nivel": "ALERTA"` when money rules 1–2 break, when payments are stuck (`atascados`), when the database can't be read or is missing payments of the last backup (`base`), when its own request to `/metricas` takes over 1000 ms (`lento`), or when that request fails (`sin_respuesta`). It logs once when an alert starts, every 5 min while it lasts, and `resuelta` when it clears (DESIGN.md, D15). Tested locally: Banco unreachable → `atascados`; threshold 1 ms → `lento`; api and lb stopped → `sin_respuesta`, then `resuelta` once they were back. | branch `e03/g8-alerta` | `tests/e03/test_e03_alerta.py` (healthy → no alert, each condition alone, threshold edge, database and `/metricas` lost at the same time, slow answer, a lost database stays on after `api` recreates empty tables and takes more new payments than it lost, and clears after a restore (real database, copy and audit query), money alerts not marked resolved while the database is down, start / repeat / resolved with a fake clock) | |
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
