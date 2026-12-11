# P08 · Aportaciones de Miguel a evidencias

Base integrada local `0ed391d` en `p08/integraciones-miguel`, con `origin/main` en `3a7b278` y el backend de Jorge en `7610923`. Referencia tras fusionar y antes de integrar: **143 aprobadas**. Suite P08 final: **84 aprobadas** (44 de Jorge, 32 propias anteriores y 8 nuevas). Suite general final: **151 aprobadas, cero fallos**. Python 3.12.16 con datos sintéticos, SQLite temporal y dependencias simuladas.

| Hito | Evidencia medida o comprobada | Evidencia pendiente |
| --- | --- | --- |
| S2/S7 · Plazo e idempotencia | Plazo HTTP parametrizado de 2 s, propagación del ID en llamadas con contexto y reintentos comunes de operaciones idempotentes. Una reserva vencida no puede confirmar tras su sustitución. | Admisión autorizada e idempotente en P06. |
| S5/S6 · Concurrencia | Prioridad y FIFO reales de SQLite. Dos workers concurrentes, vencimiento de reserva y una única confirmación. | Repetir con réplicas Docker y el volumen compartido. |
| S8 · Outbox | Transacción conjunta con la asignación. Con P02 simulado, tres envíos con el mismo ID tras caída y pérdida de acuse, un efecto. Si falla el evento se revierte la asignación. | Confirmar contrato y ejecutar el ensayo del consumidor P02. |
| S10 · Resiliencia | Cuatro críticos con Hospital lento y dos vigilantes registraron escalado a 3,070, 3,059, 3,048 y 3,038 s desde antes del POST. Con un escritor retenido y edad inicial de 4,9 s se midieron 5,256 s. Se verificó 429 en una instancia. | Retestar bajo contención tras la revisión de Jorge. Confirmar con el profesor si acepta la marca local y medir en dos réplicas. |
| S11 · Despliegue | Reinicio real del vigilante con conservación de escalados. Override de Compose y procedimiento listos para validar. | Docker no está instalado en este Mac. Capturar estado de Compose, reinicio supervisado, salud por puerto 80 y recuperación. |
| S12 · Analítica | Punto de entrada ASGI real con SQLite, ruta inspector, autorización OpenAPI Bearer, consistencia con auditoría y asignación sintética. | Captura del panel operativo y conformidad oficial. |
| R4 · Observabilidad | RED, 5xx, peticiones en curso, p50/p99, registros JSON, resultados de worker y escalado del vigilante. | Capturar logs y métricas durante un ensayo autorizado. |
| R5 · CI y prueba de dependencia | Ejecución local con Hospital/P02/Identidad simulados. | Validar CI y build de Docker tras autorización. |
