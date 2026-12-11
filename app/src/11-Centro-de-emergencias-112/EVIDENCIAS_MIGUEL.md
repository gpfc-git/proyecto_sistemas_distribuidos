# P08 · Aportaciones de Miguel a evidencias

Base de revisión: `ef2712f9a1d9954223f8b7f107b8238728942a72`. Resultados de la rama local `p08/integraciones-miguel` antes de crear commits. Las referencias y capturas se incorporan al consolidar evidencias.

| Hito | Evidencia local obtenida | Evidencia pendiente para la defensa |
| --- | --- | --- |
| S2/S7 · Plazo e idempotencia | Mocks HTTP verifican plazo configurado de 2 s, propagación del ID, espera exponencial en GET y un intento en POST sin clave. | Con núcleo y P06 acordados, cronometraje de gravedad 5 desde recepción hasta asignación o escalado persistente. |
| S8 · Outbox | SQLite temporal y destino simulado. Rollback atómico, retraso tras 503, mismo ID y cuerpo tras perder el acuse, un efecto en el receptor de prueba y cero filas pendientes al recuperar. | Captura de caída y recuperación controladas con el núcleo integrado y P02 simulado. |
| S10 · Resiliencia | Timeout y caída simulados de Hospital, apertura tras cinco fallos y recuperación. Readiness 200 con Hospital degradado. Rate limiter de plantilla devuelve 429 con Retry-After. | Dos réplicas tras nginx, disponibilidad al recrear una y prueba del límite con ambos procesos activos. |
| S11 · Despliegue | Inspección de Compose, nginx, Dockerfile y healthcheck. | `docker compose ps`, consultas HTTP en puerto 80 y evidencia de reinicio con datos persistentes. |
| S12 · Analítica | TestClient valida inspector, niveles 1–5, valores nulos, críticos y media con tiempos registrados. | Captura de `/v1/panel` con casos sintéticos persistidos por la API integrada. |
| R4 · Observabilidad | Se comprobaron RED, 5xx, en curso, p50/p99 y un registro JSON con ID de petición. | Captura de la sonda y del panel durante un fallo controlado. |
| R5 · CI y prueba de caída | Python 3.12.16, 32 aprobadas de P08 y 92 aprobadas en total, cero fallos. | Enlace a GitHub Actions tras aprobación de la PR, conformidad y build de Docker, informe de ensayo con valores reales. |
