# E03 · Pasarela de pagos

Charges a citizen on behalf of a service (Hacienda, the insurer…): cargo on the payer's account and abono on the payee's, both in the Banco. A saga with compensation. Decisions in [DESIGN.md](DESIGN.md), milestones in [EVIDENCIAS.md](EVIDENCIAS.md).

## Files and owners

One folder per owner: each person only edits their own folders. `core/` is frozen: change it only in a PR you both approve, never mixed with a feature.

```
app/src/03-Pasarela-de-pagos/
├── arranque.py            Gonzalo   starts app/main.py with our domain (no shared file touched)
├── compose.pagos.yaml     Gonzalo   docker compose override: only the uvicorn module changes
├── env.example            Gonzalo   copy to the root .env
├── core/                  FROZEN    the contract between the two halves
│   ├── modelo.py                    pagos table, states, steps, clave_banco()
│   └── dominio.py                   what app/main.py expects (router, ESQUEMA, auditoria…)
├── api/                   Gonzalo   HTTP side: never calls the Banco
│   ├── rutas.py                     POST/GET /v1/pagos, refund, analytics route
│   └── informes.py                  auditoria() and analytics (S12)
├── saga/                  Pablo     money side: background worker
│   ├── motor.py                     worker, leases, state machine
│   ├── banco.py                     calls to the Banco → Resultado
│   └── avisos.py                    events through the outbox
├── ops/                   Gonzalo   scripts run next to the service
│   ├── respaldo.py                  S9 backup
│   ├── alerta.py                    R4 alert
│   └── carga.py                     S10 load test
├── pruebas/                         test support
│   ├── falsos.py          Pablo     BancoFalso, replaces cliente.llamar
│   └── apoyo.py           both      test client with our domain
└── ignored/               local     plans and diagrams, not in Git

tests/e03/
├── test_e03_api.py        Gonzalo
├── test_e03_saga.py       Pablo
├── test_e03_caos.py       Pablo
└── test_e03_arranque.py   both
```

## Run it

```bash
cp app/src/03-Pasarela-de-pagos/env.example .env
docker compose -f compose.yaml -f app/src/03-Pasarela-de-pagos/compose.pagos.yaml --profile dev up -d --build
curl localhost/salud/listo
```

Without Docker: `python dev/identidad_falsa.py` and
`DB_RUTA=./pagos.db SERVICIO=pagos python -m uvicorn app.src.03-Pasarela-de-pagos.arranque:app --port 8000`.

Tests: `python -m pytest -q tests/e03`. Specs not done yet are marked `skip`: remove the skip in the PR that implements them.

## Workflow

- Base branch: `e03/DEV-Branch`. Feature branches start from it, and their PRs target it. It goes to `main` in one PR when the service is ready.
- Branch `<type>/e03-<short-description>`: `feat/e03-saga-cargo`, `test/e03-caos`, `docs/e03-design`.
- Commits `<type>: <short description>` with `feat`, `fix`, `docs`, `test` or `chore`.
- Tests in the same PR as the change. A bug fix brings a test that failed before.
- PR description: Summary, Changes, Notes (optional), Testing. Your partner approves; nobody approves their own PR.
- Only our folder and `tests/e03/`; keep `e03/DEV-Branch` up to date with `git merge origin/main`. If *Files changed* shows anything else, stop.
- `ignored/` is local only (plans, diagrams): share it outside Git.
