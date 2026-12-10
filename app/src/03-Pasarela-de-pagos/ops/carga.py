"""S10: load test against OUR service only (never against other teams: see the rules). OWNER: Gonzalo.

Steps of increasing rate on POST /v1/pagos and GET /v1/pagos/{id}, with a service token from
the fake Identidad. Prints requests/s, % 429, % 5xx, p50 and p99 per step. While it runs:
stop one api replica and the Banco, and screenshot /metricas for EVIDENCIAS.md.

Run:  python -m app.src.03-Pasarela-de-pagos.ops.carga --url http://localhost --pasos 5,10,20,40
"""

if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo)")
