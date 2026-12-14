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
    pendiente --> rechazado: cargo 409 / 404
    cargado --> completado: abono 201
    cargado --> compensando: abono 4xx (definitive)
    compensando --> rechazado: abono back to payer 201
    completado --> reembolsando: POST .../reembolso
    reembolsando --> reembolsado: cargo payee + abono payer
    reembolsando --> completado: cargo payee 409
    note right of compensando: internal only, GET shows "cargado"
```

## D4 · Keys towards the Banco are derived, never random

`Idempotency-Key = {pago_id}:{paso}` (`modelo.clave_banco`). Any retry, by any process, after any crash, sends the same key, so the Banco moves the money once.

## D5 · When in doubt, retry; never compensate on a doubt

Timeout, 5xx, 429 or an open circuit means **we do not know** whether the Banco did it. We retry the same step with the same key, with exponential backoff, until the Banco gives a definitive answer. Only a definitive 4xx moves the saga to another branch.
**Why:** compensating a cargo that never happened would create money.
The backoff grows from 0.1 s and is capped at 60 s (±50 % jitter); the exponent stops at 10, because `0.1 * 2 ** 1024` does not fit in a float.
A 409 is "no money" only on a cargo. A 409 on an abono (the contract has none; the Banco's `sin_cargo_previo`) is a doubt.
A 409 whose body says `clave_reutilizada` is a **key conflict** (`Resultado.CONFLICTO`): the Banco already answered that key for another body (a movement or a stored error), which is only possible after a restore (D8). Like a real payment provider, we neither reject nor switch to a new key: the payment keeps its state and step (`pendiente` on a cargo, `cargado` on an abono), `motivo` says `clave_reutilizada`, nothing is charged again, and after 10 tries it counts in `atascados` (D14), so a person reconciles it with the Banco.

## D6 · Who can read or refund

`GET /v1/pagos/{id}`: the service that created it (`creador` = its `sub`) or the inspector. Refund: only the creator, only from `completado`, full amount only; anything else is 409.
**Why:** the contract says "payer or payee", but a payment only holds IBANs, and whoever calls us is a service.

## D7 · Events

| Event | To |
|---|---|
| `pago.completado` | the creating service + `notificaciones` |
| `pago.rechazado` | `notificaciones` |
| `pago.reembolsado` | the creating service + `notificaciones` |

Always through the outbox, in the same transaction as the state change. `servicio-hacienda` → `hacienda`. A destination without a URL is skipped.

## D8 · Data: SQLite + periodic backup, CP

One SQLite file on the `datos` volume (the template's choice). Between consistency and availability we pick **consistency**: when in doubt a payment stays pending, it is never paid twice.

**Backup.** The `respaldo` container (`ops/respaldo.py`) copies the database every 5 minutes into the `copias` volume and keeps the last 24 copies (2 h). Each copy is the whole database (about 1 KB per payment) on the same disk as the database itself, so 24 h of copies could fill the disk after a load test; a restore always takes the newest copy anyway.
- It uses `sqlite3.Connection.backup()`, not `cp`. The database is in WAL mode and both replicas write at once, so `cp` could miss what is still in `servicio.db-wal`; `backup()` copies everything committed and nothing half-written.
- A copy only gets its final name (`pagos-<UTC>.db`) once it passes `integrity_check` and has the `pagos` table.
- `docker compose ps` shows `respaldo (healthy)` only if the newest copy is less than 15 minutes old.

**If the database is lost or damaged.** Restore the newest copy. Payments created after it are lost to us, together with their Idempotency-Keys, so we lose at most the last 5 minutes. The payment id is therefore not random: it is `sha256(sub + Idempotency-Key)[:12]`. When the caller retries its POST, we recreate the same id, so the Banco keys (D4) are the same and the Banco replays its answers instead of charging again; the saga then finishes the payment.
**Known limit.** That only works if the caller POSTs again. Agencia tributaria (E07) and the Aseguradora (E10) keep the `pago_id` after our 201 and from then on only `GET /v1/pagos/{id}`: after a restore they get 404 and never POST again. A payment that the Banco charged after the last copy is then reconciled by hand with the Banco, by `pago_id`. If the caller does POST again with another body, a step the Banco already recorded under its key gets `clave_reutilizada` only if that step's request changed (cargo: payer or amount; abono: payee or amount); the payment then waits for the same manual check (D5). A step the Banco never recorded just runs with the new values.

Procedure, from the repo folder on the machine:
```bash
docker compose stop api respaldo                  # nobody writes; lb answers 502 meanwhile
docker compose run --rm --no-deps respaldo python -m app.src.03-Pasarela-de-pagos.ops.respaldo restaurar
#   restores the newest copy; to pick one, add its path: /home/app/pagos-<UTC>.db
docker compose start api respaldo
curl -s localhost/v1/auditoria -H "Authorization: Bearer <inspector token>"
```
- Restoring never deletes anything: the database that was there is kept as `servicio.db.antes-<UTC>` (plus its `-wal` and `-shm`), so a wrong restore can be undone by restoring that file.
- The copy is written to a separate file and checked first; only then is the current database moved aside. A copy that fails the check, or a restore that fails halfway (disk full), leaves the current database untouched.

**Limit.** `copias` is on the same disk as `datos`: it protects against a lost or damaged database file, not against losing the machine. To keep a copy off the machine: `docker compose cp respaldo:/home/app/<copy> .`, then `scp` it.

## D9 · We load our code without touching anything shared

`arranque.py` sets `app.dominio` to our package and imports `app.main`; `compose.pagos.yaml` only changes the uvicorn module. If issue #5 (`DOMINIO_CARPETA`) is merged, we switch to it and delete `arranque.py`.

## D10 · We depend only on contracts

We follow the OpenAPI contracts literally and do not wait for any agreement with other teams. Others use our endpoints as the contract says. Compensation is a plain `POST /v1/abonos` to the payer.

## D11 · Fakes

Until the real Banco is up, `falsos.BancoFalso` replaces `app.comun.cliente.llamar` in tests and in local work. The CI chaos test uses it too.

## D12 · Payer and payee must differ

`pagador_iban == cobrador_iban` → 400 `mismo_iban`. It is checked before `ejecutar_idempotente`, like the pydantic checks, so no 400 is stored under the key: the caller can fix the body and retry with the same key.
**Why:** paying yourself moves no money but creates two Banco movements and saga work. The contract lets us reject invalid input with 400.

## D13 · Refunds: what is stored under the key, and one attempt only

`POST /v1/pagos/{id}/reembolso` checks 404, 403 and "still `pendiente` or `cargado`" (409 `aun_en_curso`) **before** `ejecutar_idempotente`, so those answers are not stored: the caller can retry with the same key once the payment is `completado`. Final refusals are checked inside the transaction and stored (409 `no_reembolsable`: rechazado, reembolsado, or a refund already under way). A retry with the same key replays the 201 during the refund and after it.
Only **one refund attempt** per payment: if `reembolso_cargo` gets `SIN_SALDO`, the saga returns the payment to `completado`/`fin` with a `motivo`, and a later refund gets 409 `reembolso_ya_intentado`.
**Why:** the Banco stores its 409 under `{id}:reembolso_cargo` (D4), so a second attempt would get the same 409 back and silently fail. On a `completado`/`fin` payment only a failed refund leaves a `motivo` (`saga/motor.py` clears it on every success): keep it that way.

## D14 · Audit counters and "stuck"

`GET /v1/auditoria` returns the fiche's fields (`completados`, `rechazados`, `importe_completado_cent`, `pendientes` = `pendiente` + `cargado`) plus `reembolsados`, `eventos_pendientes`, and two counters that must always be 0: `completados_sin_cargo_o_abono` (rule 1: a `completado` without a `cargo` and an `abono` of the same amount in `pagos_movimientos`) and `rechazados_con_cargo_sin_compensar` (rule 2). Rule 3 (never charged twice) is enforced by D4 and the `(pago_id, paso)` key, not counted.
`atascados` = unfinished payments whose current step has failed `ATASCADO_INTENTOS` (10) times in a row, about 3–4 minutes of Banco trouble with the saga's backoff. G8's alert uses it.
**Why:** the saga updates `actualizado` on every retry and nothing stores when a step started. Counting by age since `creado` would flag every refund of a payment older than the limit. `intentos` resets on every step that succeeds, so it only grows while the Banco keeps failing. If the backoff changes, revisit the 10.

## Naming

Our own code, comments and docs are in English. Contract fields and states stay as the contract writes them (`pagador_iban`, `completado`…), and so do the template's Spanish names that we have to provide (`router`, `ESQUEMA`, `auditoria`…).
