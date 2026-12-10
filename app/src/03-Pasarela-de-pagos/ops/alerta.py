"""R4: one alert. OWNER: Gonzalo.

Polls our own /metricas and /v1/auditoria every few seconds and logs a JSON line with
"nivel": "ALERTA" when something is wrong, so it shows up in `docker compose logs` and in the
dashboard screenshot. Candidates (pick one or two and write why in DESIGN.md):
  - p99_ms above a threshold
  - errores_5xx growing
  - eventos_pendientes growing (a destination is down)
  - payments stuck in pendiente/cargado for more than N minutes (the Banco is down)

Run:  python -m app.src.03-Pasarela-de-pagos.ops.alerta
"""

if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo)")
