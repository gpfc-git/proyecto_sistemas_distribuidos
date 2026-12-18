# E03 · Pasarela de pagos · Design decisions

Agreed decisions, one per entry. When a new one is agreed, add it here in the same PR as the code.
Code refers to them as `DESIGN.md, Dn`.

Sources: our fiche is `docs/fichas/P03_pagos.md` and our contract `docs/contratos/P03_pagos.openapi.yaml`;
the Banco's contract is `docs/contratos/P04_banco.openapi.yaml`.

## D1 · The API never calls the Banco

`POST /v1/pagos` stores the payment as `pendiente` and answers `201 {id, estado}` at once. A background worker does the money part.
**Why:** if the Banco is slow or down, our API stays fast and up (resilience is 35 % of the grade). Hacienda already polls `GET /v1/pagos/{id}` while the state is `pendiente` or `cargado`.

## D2 · Every process runs a worker; payments are claimed with a lease

2 replicas × 2 uvicorn workers = 4 processes on one SQLite file. A worker claims payments in a `BEGIN IMMEDIATE` transaction by setting `lease_dueno` and `lease_hasta`. A claim that expires (the process died) is picked up by another.
**Why:** no state in memory, no double work, and killing a replica does not strand a payment.

## D3 · State machine

Public `estado` (contract): `pendiente`, `cargado`, `completado`, `rechazado`, `reembolsado`. Internal `paso` drives the worker. Full table in `saga/motor.py`.

```mermaid
stateDiagram-v2
    [*] --> pendiente: POST /v1/pagos
    pendiente --> cargado: cargo 201
    pendiente --> rechazado: cargo 409 / 404 / 400
    cargado --> completado: abono 201
    cargado --> compensando: abono 404 / 400 (definitive)
    compensando --> rechazado: abono back to payer 201
    completado --> reembolsando: POST .../reembolso
    reembolsando --> reembolsado: cargo payee + abono payer
    reembolsando --> completado: cargo payee 409 / 404 / 400
    reembolsando --> completado: abono payer 404 / 400, then compensa returns the cargo to the payee
    note right of compensando: internal only, GET shows "cargado"
```

## D4 · Keys towards the Banco are derived, never random

`Idempotency-Key = {pago_id}:{paso}` (`modelo.clave_banco`). Any retry, by any process, after any crash, sends the same key, so the Banco moves the money once.

## D5 · When in doubt, retry; never compensate on a doubt

Timeout, 5xx, 429 or an open circuit means **we do not know** whether the Banco did it. We retry the same step with the same key, with exponential backoff, until the Banco gives a definitive answer. Only a definitive answer moves the saga to another branch: 409 on a cargo (no balance), 404 (no such account) or 400 (invalid input in any field). A 404 or 400 counts only with the contract's error body (a JSON object with an `error` field): a bare `{"detail": "Not Found"}` (no such route) or an HTML page (a proxy) did not come from the account check, and may follow an earlier attempt whose 201 was lost, so it is a doubt. We check the shape, not the Banco's `error` codes: the contract does not fix them (D10), and every service runs the same `app/main.py`, whose unknown-route 404 has no `error`. The Banco moves no money on any of them, and it will give the same answer to every retry, so retrying a 400 would leave a charged payer waiting forever.
**Why:** compensating a cargo that never happened would create money.
The backoff grows from 0.1 s and is capped at 60 s (±50 % jitter); the exponent stops at 10, because `0.1 * 2 ** 1024` does not fit in a float.
A 409 is "no money" only on a cargo. A 409 on an abono (the contract has none; the Banco's `sin_cargo_previo`) is a doubt.
A 409 whose body says `clave_reutilizada` is a **key conflict** (`Resultado.CONFLICTO`): the Banco already answered that key for another body (a movement or a stored error), which is only possible after a restore (D8). Like a real payment provider, we neither reject nor switch to a new key: the payment keeps its state and step (`pendiente` on a cargo, `cargado` on an abono), `motivo` says `clave_reutilizada`, nothing is charged again, and after 10 tries it counts in `atascados` (D14), so a person reconciles it with the Banco.

## D6 · Who can read or refund

`GET /v1/pagos/{id}`: the service that created it (`creador` = its `sub`) or the inspector; anyone else gets 403.
Refund: only the creator (403 for anyone else), only from `completado` (else 409, D13), full amount only.

**Where this differs from the contract:** it says "payer or payee" for the GET and "payee" for the refund. We use the creator instead:

| Caller | In its payments | GET | Refund |
|---|---|---|---|
| Hacienda | creator and payee | yes | yes, as in the contract |
| Aseguradora | creator and payer | yes | yes, although the contract gives it to the payee |
| Citizen who pays, hospital that is paid | payer / payee, not the creator | 403, although the contract allows it | 403, although the contract allows the payee |

**Why:** a payment only holds IBANs, and only the Banco knows who owns each one. We could ask it with `GET /v1/cuentas/{iban}` and the caller's own token (it answers only the owner or an inspector), but then reading a payment would depend on the Banco being up, against D1, and we would be passing on someone else's token. Letting any service read any payment would show everyone's payments to the whole city.
**Known limits:** the payer and the payee cannot see the payment here (the payer is told the result by Notificaciones, D7), and a refund asked by the Aseguradora takes the money back from the hospital without asking it. Accepted: the only two services that call us, Hacienda and the Aseguradora, read only payments they created, and neither asks for refunds today.

## D7 · Events

| Event | To |
|---|---|
| `pago.completado` | `notificaciones` |
| `pago.rechazado` | `notificaciones` |
| `pago.reembolsado` | `notificaciones` |

The teacher's fiches name Notificaciones as the only consumer of our events ("avisar al pagador"); Hacienda and the Aseguradora read `GET /v1/pagos/{id}` instead, so we do not send them events nobody reads. One event each time a payment reaches a **new** final state (a failed refund, completado → completado, sends nothing). Always through the outbox, in the same transaction as the state change, so it is never lost and queued only once; the outbox may resend the same event (same id) until it gets a 2xx, and the receiver drops repeats. `datos`: `{id, estado, pagador_iban, cobrador_iban, importe_cent, concepto, motivo}`. Without a Notificaciones URL nothing is published: the tests use this to stay away from the real service.

## D8 · Data: SQLite + periodic backup, CP

One SQLite file on the `datos` volume (the template's choice). Between consistency and availability we pick **consistency**: when in doubt a payment stays pending, it is never paid twice.

**Backup.** The `respaldo` container (`ops/respaldo.py`) copies the database every 5 minutes into the `copias` volume and keeps the last 24 copies (2 h). Each copy is the whole database (about 1 KB per payment) on the same disk as the database itself, so 24 h of copies could fill the disk after a load test; a restore always takes the newest copy anyway.
- It uses `sqlite3.Connection.backup()`, not `cp`. The database is in WAL mode and both replicas write at once, so `cp` could miss what is still in `servicio.db-wal`; `backup()` copies everything committed and nothing half-written.
- A copy only gets its final name (`pagos-<UTC>.db`) once it passes `integrity_check` and has the `pagos` table.
- **A lost database is never copied.** When `api` restarts without its database it creates empty tables, and that looks like a valid database. Payments are never deleted, so if any payment of the newest copy is missing, `respaldo` refuses the copy and keeps the good ones. It compares ids, not totals: an empty database can soon take more new payments than it lost. Until someone restores, there are no new copies and `respaldo` turns unhealthy after 15 minutes.
- `docker compose ps` shows `respaldo (healthy)` only if the newest copy is less than 15 minutes old.

**If the database is lost or damaged.** Restore the newest copy. Payments created after it are lost to us, together with their Idempotency-Keys, so we lose at most the last 5 minutes. The payment id is therefore not random: it is `sha256(sub + Idempotency-Key)[:12]`. When the caller retries its POST, we recreate the same id, so the Banco keys (D4) are the same and the Banco replays its answers instead of charging again; the saga then finishes the payment.
**Known limit.** That only works if the caller POSTs again. Agencia tributaria (E07) and the Aseguradora (E10) keep the `pago_id` after our 201 and from then on only `GET /v1/pagos/{id}`: after a restore they get 404 and never POST again. A payment that the Banco charged after the last copy is then reconciled by hand with the Banco, by `pago_id`. If the caller does POST again with another body, a step the Banco already recorded under its key gets `clave_reutilizada` only if that step's request changed (cargo: payer or amount; abono: payee or amount); the payment then waits for the same manual check (D5). A step the Banco never recorded just runs with the new values.

Procedure, from the repo folder on the machine:
```bash
docker compose stop api respaldo alerta           # nobody has the database open; lb answers 503 meanwhile
docker compose run --rm --no-deps respaldo python -m app.src.03-Pasarela-de-pagos.ops.respaldo restaurar
#   restores the newest copy; to pick one, add its path: /home/app/pagos-<UTC>.db
docker compose start api respaldo alerta
curl -s localhost/v1/auditoria -H "Authorization: Bearer <inspector token>"
```
- Restoring never deletes anything: the database that was there is kept as `servicio.db.antes-<UTC>` (plus its `-wal` and `-shm`), so a wrong restore can be undone by restoring that file. Payments taken on the empty database before the restore are in there too.
- If you restore an older copy on purpose, the copies with payments that it doesn't have are renamed to `.apartada` (the command prints them). They are kept but no longer count, so new copies work again. Nothing deletes them: remove them by hand to free the disk.
- To start again from zero on purpose, remove both volumes, `datos` and `copias`.
- The copy is written to a separate file and checked first; only then is the current database moved aside. A copy that fails the check, or a restore that fails halfway (disk full), leaves the current database untouched.

**Limit.** `copias` is on the same disk as `datos`: it protects against a lost or damaged database file, not against losing the machine. To keep a copy off the machine: `docker compose cp respaldo:/home/app/<copy> .`, then `scp` it.

## D9 · We load our code without touching anything shared

`arranque.py` sets `app.dominio` to our package and imports `app.main`; `compose.pagos.yaml` only changes the uvicorn module. If issue #5 (`DOMINIO_CARPETA`) is merged, we switch to it and delete `arranque.py`.

## D10 · We depend only on contracts

We follow the OpenAPI contracts literally, except for who may read or refund a payment (D6), and do not wait for any agreement with other teams. Others use our endpoints as the contract says. Compensation is a plain `POST /v1/abonos` back to whoever the last cargo charged: the payer, or the payee during a refund (D13).

## D11 · Fakes

Until the real Banco is up, `falsos.BancoFalso` replaces `app.comun.cliente.llamar` in tests and in local work. The CI chaos test uses it too.

## D12 · Payer and payee must differ

`pagador_iban == cobrador_iban` → 400 `mismo_iban`. It is checked before `ejecutar_idempotente`, like the pydantic checks, so no 400 is stored under the key: the caller can fix the body and retry with the same key.
**Why:** paying yourself moves no money but creates two Banco movements and saga work. The contract lets us reject invalid input with 400.

## D13 · Refunds: what is stored under the key, and one attempt only

`POST /v1/pagos/{id}/reembolso` checks 404, 403 and "still `pendiente` or `cargado`" (409 `aun_en_curso`) **before** `ejecutar_idempotente`, so those answers are not stored: the caller can retry with the same key once the payment is `completado`. Final refusals are checked inside the transaction and stored (409 `no_reembolsable`: rechazado, reembolsado, or a refund already under way). A retry with the same key replays the 201 during the refund and after it.
The contract asks for a JSON object as body but defines no fields, so we accept any object and use it only for the key: the same key with another body gets 409 `clave_reutilizada`. No body, or one that isn't an object, gets 400 and doesn't use up the key.
Only **one refund attempt** per payment: if `reembolso_cargo` gets `SIN_SALDO` (409) or `NO_EXISTE` (404 or 400: no such account, or the Banco does not accept the input), the saga returns the payment to `completado`/`fin` with a `motivo`, and a later refund gets 409 `reembolso_ya_intentado`.
**Why:** a second attempt sends the same key and the same body, so it would get the same 409, 404 or 400 back (the Banco stores its answer under `{id}:reembolso_cargo`, D4) and silently fail. Stopping is safe: nothing has moved yet. Once `reembolso_cargo` has succeeded, the money has left the cobrador: `reembolso_abono` retries only an unknown answer. A definitive 404 or 400 (the pagador's account is gone or not accepted) sends the payment to `compensa`, which returns the amount to the **cobrador** under the key `{id}:compensa` (normal-flow compensation can never come before a refund in the same payment: it ends `rechazado`, which can never be refunded), and the payment goes back to `completado`/`fin`, keeping a `motivo` on purpose so a new refund gets 409 `reembolso_ya_intentado`. `compensa` credits the pagador when the payment is `cargado` and the cobrador when it is `completado`. An unknown answer or a key conflict (`CONFLICTO`, D5) is retried with the same key. If the cobrador's account is refused too, `compensa` retries forever, as in the normal flow, and the payment shows up in `atascados` (D14).
**Deploy rule:** older code compensates a `completado` payment to the *payer*. Never run it next to this code (no rolling update, before a rollback, stop both replicas and only then check that no refund is in `compensa`): `docker compose up -d --build` replaces both replicas together. On a `completado`/`fin` payment only a failed refund leaves a `motivo` (`saga/motor.py` clears it on every success): keep it that way.

## D14 · Audit counters and "stuck"

`GET /v1/auditoria` returns the fiche's fields (`completados`, `rechazados`, `importe_completado_cent`, `pendientes` = payments with work left, `paso != 'fin'`) plus `reembolsados`, `eventos_pendientes`, and two counters that must always be 0: `completados_sin_cargo_o_abono` (rule 1: a `completado` without a `cargo` and an `abono` of the same amount in `pagos_movimientos`) and `rechazados_con_cargo_sin_compensar` (rule 2). Rule 3 (never charged twice) is enforced by D4 and the `(pago_id, paso)` key, not counted.
`atascados` = unfinished payments whose current step has failed `ATASCADO_INTENTOS` (10) times in a row, about 3–4 minutes of Banco trouble with the saga's backoff. G8's alert uses it.
A refund under way counts in both `completados` (its public state, and the rules still apply to it) and `pendientes`, so the counters don't add up to the number of payments while refunds are running.
**Why:** the saga updates `actualizado` on every retry and nothing stores when a step started. Counting by age since `creado` would flag every refund of a payment older than the limit. `intentos` resets on every step that succeeds, so it only grows while the Banco keeps failing. If the backoff changes, revisit the 10.

## D15 · Alert (R4)

The `alerta` container (`ops/alerta.py`) checks every 15 s and writes a JSON log line with `"nivel": "ALERTA"`. To watch it: `docker compose logs -f alerta | grep ALERTA`.

| Alert | Fires when | Source | What it means |
|---|---|---|---|
| `dinero` | `completados_sin_cargo_o_abono > 0` or `rechazados_con_cargo_sin_compensar > 0` | database | The teacher's rule 1 or 2 is broken. Should never happen. |
| `atascados` | `atascados > 0` (D14) | database | A step has failed 10 times in a row, about 3 minutes: the Banco is down or answers something we don't handle. |
| `base` | the database can't be read, or payments of the newest copy are missing from it | database and `copias` | If it lasts, the database is lost or damaged: restore the last copy (D8). |
| `lento` | `GET http://lb/metricas` takes more than `ALERTA_LENTO_MS` (1000) | the alert's own request | We are slow right now, usually under attack. |
| `sin_respuesta` | that request fails or takes more than 3 s | the same request | Both replicas, nginx or the database are down. |

- **Only when things change.** An alert is logged when it starts, again every 5 minutes while it lasts, and `resuelta: <name>` (INFO) once it clears. Four lines a minute during a long Banco outage would bury everything else in the logs.
- **The counters come straight from the shared database** (`informes.auditoria`), the same numbers as `GET /v1/auditoria`, without an inspector token.
- **The two checks fail separately.** Losing the database doesn't silence `sin_respuesta`, or the other way round.
- **A lost database doesn't look "resolved" after a restart.** `api` creates empty tables when it starts, so being readable isn't enough. `base` uses the same check as the backup (`respaldo.perdidos`, D8), so it stays on until someone restores, even if `alerta` restarts or new payments arrive. It can only notice payments that are already in a copy: before the first copy with payments there is nothing to compare with, or to restore.
- **While `base` is on, `dinero` and `atascados` are not marked `resuelta`:** we can't check them.
- **We time our own request instead of reading `p99_ms`.** `/metricas` lives in each process's memory: with 2 replicas × 2 workers, each poll through nginx reads one of 4 processes, and its p99 covers that process's last 2000 requests. After an attack it would stay high for hours, and the alert would flip on and off depending on which process answered. One sample every 15 s can miss a short spike. For the same reason `errores_5xx` can't be compared between two polls, so we don't alert on it growing.
- **No alert on `eventos_pendientes`:** while Notificaciones doesn't take our events yet, it would always be on.

## D16 · Limits and outages (S10)

**Our own `nginx.conf`.** `compose.pagos.yaml` mounts it over the shared one. It is the shared file plus:

| What | Why |
|---|---|
| 20 req/s per token, burst of 20 | `LIMITE_RPS=20` is counted in each process. With 2 replicas × 2 workers, one client really got up to 80 req/s. |
| nginx's own 429, 413 and 503 in the contract's JSON, with `Retry-After` on 429 and 503 | The shared file answers in HTML and without `Retry-After`. |
| Too many connections from one IP (50) gives 429, not 503 | It is the client's excess, not an outage of ours. |
| `/salud/vivo`, `/salud/listo`, `/info` and `/metricas` have their own limit per IP: 20 req/s, burst of 40, 10 connections, 2 s timeout (copied from the shared file on `main`) | The probe must not get a 429 because someone attacks the API from its IP, and nobody can load the replicas through `/metricas`. |
| Looks up the name `api` again every 5 s | nginx normally does it only when it starts. If only the replicas are recreated they get new addresses, and every request would get 503 until nginx restarts. |

The 50 req/s per IP of the shared file stays: it is the only limit that counts requests without a token. **Known limit:** nginx counts by token, not by `sub`. A caller with several processes, each with its own token, gets 20 req/s for each.

**What happens in each outage.** Measured with `ops/carga.py` on a laptop, 2026-12-15, against a fake Banco. These are not the city machine's numbers. Half the requests create payments, half read them.

| Case | Result |
|---|---|
| 5, 10, 20 and 40 req/s | No failures. p99 104, 109, 130 and 760 ms. |
| 60 and 80 req/s from one IP | The excess gets 429 (102 and 505), always with `Retry-After`. `/salud/listo` answered 200 every time. |
| One client at 40 req/s | 380 of 800 get 429. One POST failed (see below). |
| A replica stopped, then killed, at 20 req/s | No failures: nginx uses the other one. p99 138 and 317 ms. |
| Banco frozen for 60 s at 10 req/s | Every POST still gets 201. The circuit opens, 300 payments wait as `pendiente`, and all are `completado` 55 s after the load ends. |

After every run, accepted payments = `completado` payments, both rule counters were 0, and the amount the fake Banco charged, the amount it paid out and our audit matched to the cent.

**Weak point: writes wait for each other.** SQLite takes one writer at a time, so a POST queues behind the saga's writes. Reads never took more than 98 ms, but 12 of 3183 POSTs took more than 2 s and one took 5.4 s: nginx gave up at 5 s and the caller got a 503. That payment *was* stored, which is why the caller must repeat with the same key: it gets the same payment back, and is charged once.

## D17 · Public panel for the defence

The defence asks for a QR so the class can use our service live, but only services can create payments, and `/docs` without a token answers 401 to every call. `GET /v1/panel` needs no token and shows payments per state (count and amount) and the last 8 changes, reloading every 2 s (`api/informes.py`: `panel`).

- **Shared database, not `/metricas`:** each replica keeps its own counters, so reloading `/metricas` jumped between two numbers. The panel reads SQLite in one read transaction, so both replicas show the same thing.
- **What it hides:** ids, IBANs and `concepto`. Amounts per state are shown on purpose, a team decision; `/v1/auditoria` stays inspector-only. No text written by a user reaches the HTML, so there is nothing to escape.
- **Load:** a class behind one IP reloading every 2 s is about 15 req/s, under the 50 req/s per IP of `nginx.conf`.

## Naming

Our own code, comments and docs are in English. Contract fields and states stay as the contract writes them (`pagador_iban`, `completado`…), and so do the template's Spanish names that we have to provide (`router`, `ESQUEMA`, `auditoria`…).
