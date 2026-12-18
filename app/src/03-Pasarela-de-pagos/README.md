# E03 · Pasarela de pagos

Charges a citizen on behalf of a service (Hacienda, the insurer…): cargo on the payer's account and abono on the payee's, both in the Banco. A saga with compensation. Decisions in [DESIGN.md](DESIGN.md), milestones in [EVIDENCIAS.md](EVIDENCIAS.md).

## Files and owners

One folder per owner: each person only edits their own folders. `core/` is frozen: change it only in a PR you both approve, never mixed with a feature.

```
app/src/03-Pasarela-de-pagos/
├── arranque.py            Gonzalo   starts app/main.py with our domain (no shared file touched)
├── compose.pagos.yaml     Gonzalo   docker compose override: our uvicorn module, nginx.conf, backup and alert
├── nginx.conf             Gonzalo   the shared one plus our limits and JSON errors (D16)
├── env.example            Gonzalo   copy to the root .env
├── core/                  FROZEN    the contract between the two halves
│   ├── modelo.py                    pagos table, states, steps, clave_banco()
│   └── dominio.py                   what app/main.py expects (router, ESQUEMA, auditoria…)
├── api/                   Gonzalo   HTTP side: never calls the Banco
│   ├── rutas.py                     POST/GET /v1/pagos, refund, analytics and panel routes
│   └── informes.py                  auditoria(), analytics (S12) and the public panel (D17)
├── saga/                  Pablo     money side: background worker
│   ├── motor.py                     worker, leases, state machine
│   ├── banco.py                     calls to the Banco → Resultado
│   └── avisos.py                    events through the outbox
├── evidencias/                     screenshots cited in EVIDENCIAS.md
├── ops/                   Gonzalo   scripts run next to the service
│   ├── respaldo.py                  S9 backup
│   ├── alerta.py                    R4 alert
│   ├── carga.py                     S10 load test
│   ├── banco_falso.py               S10 BancoFalso over HTTP, only for the load test
│   └── compose.carga.yaml           S10 load mode: fake Identidad and Banco, its own database
├── pruebas/                         test support
│   ├── falsos.py          Pablo     BancoFalso, replaces cliente.llamar
│   └── apoyo.py           both      test client with our domain
└── ignored/               local     plans and diagrams, not in Git

tests/e03/
├── test_e03_api.py        Gonzalo
├── test_e03_saga.py       Pablo
├── test_e03_caos.py       Pablo
├── test_e03_despliegue.py Gonzalo
├── test_e03_respaldo.py   Gonzalo
├── test_e03_alerta.py     Gonzalo
├── test_e03_carga.py      Gonzalo
└── test_e03_arranque.py   both
```

## Run it

```bash
cp app/src/03-Pasarela-de-pagos/env.example .env    # then uncomment the "solo en local" block
docker compose --profile dev up -d --build          # .env sets COMPOSE_FILE: no -f flags needed
curl localhost/salud/listo
```

Without Docker: `python dev/identidad_falsa.py` and
`DB_RUTA=./pagos.db SERVICIO=pagos python -m uvicorn app.src.03-Pasarela-de-pagos.arranque:app --port 8000`.

## Load test (S10)

Only on your own computer, never on the city machine: there, every payment goes to the real Banco. Stop the normal local stack first, since both use port 80.

```bash
DC="docker compose -p pagos-carga -f compose.yaml -f app/src/03-Pasarela-de-pagos/compose.pagos.yaml -f app/src/03-Pasarela-de-pagos/ops/compose.carga.yaml --profile dev"
$DC up -d --build
python -m app.src.03-Pasarela-de-pagos.ops.carga --pasos 5,10,20,40    # one line per step, then checks that the money adds up
$DC down -v                                                            # deletes only the load test's own database
```

- One client over its limit: `--subs 1 --pasos 40`.
- Outages, from another terminal while it runs: `docker stop pagos-carga-api-2` (then `docker start`), or `docker pause pagos-carga-banco-falso-1` (then `docker unpause`). Pause the Banco, don't stop it: its balances live in memory.
- What to expect: DESIGN.md, D16.

## Public panel

`GET /v1/panel`, no token: an HTML page that reloads every 2 s with the payments per state (count and amount) and the last 8 changes. It is the QR of the defence (slide 13). Both replicas show the same numbers because it reads the shared database; the template's `/metricas` counts per replica. Why it is public and what it hides: DESIGN.md, D17.

## Deploy on the city machine (S11)

From the home folder on the machine, over SSH:

```bash
git clone -b e03/DEV-Branch https://github.com/gpfc-git/proyecto_sistemas_distribuidos.git   # our code reaches main only at J6
cd proyecto_sistemas_distribuidos
cp app/src/03-Pasarela-de-pagos/env.example .env    # fill in SERVICIO_CLAVE; leave the local block commented
python3 -m json.tool ciudad.json >/dev/null && echo "ciudad.json OK"   # a broken file stops replicas from starting
docker compose up -d --build
docker compose ps                                   # api-1, api-2 and lb (healthy)
curl -s localhost/info                              # pagos, P03, [identidad, banco, notificaciones]
docker compose exec api python -c "from app.comun import cliente; cliente.token_servicio(); print('token OK')"   # SERVICIO_CLAVE works
```

- URLs of the other services come from `ciudad.json`. Never put an empty `URL_*` or `IDENTIDAD_URL` in `.env`: it wins over `ciudad.json`.
- Restart check: crash a replica from inside, `docker exec <an api container> python -c "import os,signal; os.kill(1, signal.SIGTERM)"`, and watch `docker compose ps` bring it back `(healthy)`. Not `docker kill`: Docker treats that as a manual stop and `restart: unless-stopped` leaves it down.
- New version: `git pull && docker compose up -d --build --force-recreate`, without naming a service: naming `api` would leave `respaldo` and `alerta` on the old code, or never create them. `--force-recreate` is what applies a new `ciudad.json` (another team's IP): it isn't in the image, it's read only at startup, and the mount keeps the old file until the container is recreated.
- Deploy only between attack rounds: both replicas restart at once, and the probe sees 503s until they are healthy again.
- Our own address goes in `ciudad.json` (`"pagos"`) through a separate PR to `main`: it's a shared file.
- Backups (S9): the `respaldo` container keeps a copy every 5 minutes in the `copias` volume (`docker compose exec respaldo ls /home/app`). To restore, follow DESIGN.md, D8.
- Alert (R4): `docker compose logs -f alerta | grep ALERTA`. What each alert means: DESIGN.md, D15.

Tests: `python -m pytest -q tests/e03`. Specs not done yet are marked `skip`: remove the skip in the PR that implements them.

## Workflow

- Base branch: `e03/DEV-Branch`. Feature branches start from it, and their PRs target it. It goes to `main` in one PR when the service is ready.
- Branch `<type>/e03-<short-description>`: `feat/e03-saga-cargo`, `test/e03-caos`, `docs/e03-design`.
- Commits `<type>: <short description>` with `feat`, `fix`, `docs`, `test` or `chore`.
- Tests in the same PR as the change. A bug fix brings a test that failed before.
- PR description: Summary, Changes, Notes (optional), Testing. Your partner approves; nobody approves their own PR.
- Only our folder and `tests/e03/`; keep `e03/DEV-Branch` up to date with `git merge origin/main`. If *Files changed* shows anything else, stop.
- `ignored/` is local only (plans, diagrams): share it outside Git.
