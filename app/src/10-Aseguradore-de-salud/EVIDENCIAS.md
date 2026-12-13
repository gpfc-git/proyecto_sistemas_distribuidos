# Evidencias · Pareja P07 (equipo 10) · Aseguradora de salud

Una fila por hito. Cada evidencia tiene que poder abrirse: un commit, una prueba que pasa, una captura o un vídeo corto.

| Hito | Sesión | Qué hemos hecho | Commit / etiqueta | Prueba | Captura |
|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | | `e10-hito-idempotencia` | `tests/...` | |
| API según el contrato OpenAPI | S3, S4, S7 | | | | |
| Concurrencia sin carreras | S5, S6 | | | | |
| Eventos con outbox, sin perder ni duplicar | S8 | | | | |
| Datos: réplica o decisión CAP justificada | S9 | | | | |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | | | | |
| Arranque con una orden, salud y reinicio | S11 | | | | |
| Analítica o cómputo por lotes | S12 | | | | |
| Métricas, registros y alertas | R4 | | | | |
| CI en verde y prueba de caos propia | R5 | | | | |

## Ensayo del 11 de diciembre

| Qué nos hizo el profesor | Qué vimos en el panel | Qué falló | Qué cambiamos (commit) |
|---|---|---|---|
| Revisó con nosotros, punto por punto, qué parte del contrato común cumple el servicio desplegado en Azure (`68.221.161.181`). | `/salud/vivo` 200; `/salud/listo` 200 con `pagos` e `identidad` en `cerrado`; `/info` correcto (aseguradora, P07, v1). | La salud no reflejaba el estado real de las dependencias: Identidad solo responde por `https://` y teníamos `http://`, así que no se podían pedir tokens ni descargar el JWKS. Como el cortacircuitos sigue `cerrado` mientras no se llama, `/salud/listo` daba `listo` igualmente. | URL de Identidad cambiada a `https://` (PR `fix/identidad-https`, commit: _pendiente_). |
| Pidió ver las métricas y la verificación de tokens. | `/metricas` responde con peticiones, errores 5xx, en curso, p50 y p99 (métricas RED). `/v1/auditoria` sin token da 401. | No teníamos ninguna evidencia de las métricas RED bajo carga ni de una alerta, y la verificación de tokens contra Identidad no funcionaba (punto anterior). | Pendiente: captura de `/metricas` antes y después de carga contra nuestro servidor, y `alerta.py` (R4). |
| Pidió las evidencias de cada hito. | — | `EVIDENCIAS.md` estaba vacío: sin commits, pruebas ni capturas. | Pendiente: rellenar cada hito con commit, prueba y captura. |
| Preguntó por la concurrencia. | — | El código y `test_e10_concurrencia.py` existen, pero no había ninguna evidencia que enseñar. | Pendiente: captura de la prueba de 20 hilos que crea 1 solo siniestro. |
| Preguntó por los eventos con outbox. | `eventos_pendientes: 0` en `/metricas`. | El consumo de `ingreso.creado` y `alta.medica` aún no estaba en `main` (PR #28 abierta), y no había prueba de que un evento repetido se procese una sola vez. | Pendiente: fusionar la PR #28, desplegar y capturar el evento repetido y el outbox vaciándose cuando el Hospital vuelve. |
| Preguntó por el cortacircuitos y el arranque. | — | No teníamos nada que enseñar: ni prueba del cortacircuitos abriéndose ni evidencia del arranque con una orden y del reinicio. | Pendiente: tirar Pagos en local y capturar el paso a `abierto`; captura de `docker compose ps` (todo *healthy*) y de una réplica que se reinicia sola. |

## Día 18

Línea de tiempo del ataque, con capturas de nuestro panel.
