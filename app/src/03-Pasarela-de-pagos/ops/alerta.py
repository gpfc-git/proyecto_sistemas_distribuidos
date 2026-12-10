"""R4: una alerta. RESPONSABLE: Gonzalo.

Consulta nuestros /metricas y /v1/auditoria cada pocos segundos y escribe una línea JSON con
"nivel": "ALERTA" cuando algo va mal, para que salga en `docker compose logs` y en la captura
del panel. Candidatas (elegir una o dos y explicar por qué en DESIGN.md):
  - p99_ms por encima de un umbral
  - errores_5xx creciendo
  - eventos_pendientes creciendo (un destino está caído)
  - pagos atascados en pendiente/cargado más de N minutos (el Banco está caído)

Ejecutar:  python -m app.src.03-Pasarela-de-pagos.ops.alerta
"""

if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo)")
