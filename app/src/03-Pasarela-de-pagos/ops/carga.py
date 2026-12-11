"""S10: prueba de carga SOLO contra nuestro servicio (nunca contra otros equipos: ver las reglas). RESPONSABLE: Gonzalo.

Escalones de ritmo creciente sobre POST /v1/pagos y GET /v1/pagos/{id}, con un token de servicio
de la Identidad falsa. Imprime peticiones/s, % 429, % 5xx, p50 y p99 por escalón. Mientras corre:
parar una réplica de api y el Banco, y hacer captura de /metricas para EVIDENCIAS.md.

Ejecutar:  python -m app.src.03-Pasarela-de-pagos.ops.carga --url http://localhost --pasos 5,10,20,40
"""

if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo)")
