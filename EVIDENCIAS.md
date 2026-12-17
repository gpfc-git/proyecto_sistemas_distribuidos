# Evidencias · Pareja P01 · Identidad digital

Una fila por hito. Cada evidencia tiene que poder abrirse: un commit, una prueba que pasa, una captura o un vídeo corto.

| Hito | Sesión | Qué hemos hecho | Commit / etiqueta | Prueba | Captura |
|---|---|---|---|---|---|
| Plazos, reintentos e idempotencia | S2, S7 | `POST /v1/usuarios` y `/v1/claves/rotacion` con Idempotency-Key en la misma transacción (plantilla); la huella no guarda la clave en claro. Llamadas salientes con plazo de 2 s; los reintentos (espera exponencial con jitter) solo se hacen si la llamada es idempotente. | `hito-idempotencia` | `tests/test_api.py::test_alta_de_usuario` (repetición, clave reutilizada y falta de clave) | |
| API según el contrato OpenAPI | S3, S4, S7 | 5 endpoints de la ficha: tokens RS256 de 15 min, JWKS con `Cache-Control: max-age=600`, alta/lectura de usuarios y rotación (la clave anterior sigue publicada 15 min). Roles comprobados en cada ruta y claves con scrypt y sal propia. | | `tests/test_api.py::test_tokens_y_jwks`, `::test_sin_token_caducado_o_firma_mala_401`, `::test_leer_usuario_sin_clave`, `::test_rotacion`; `tests/test_identidad_core.py::test_rotacion_la_anterior_sigue_valiendo_y_luego_se_retira` | |
| Concurrencia sin carreras | S5, S6 | Claves, usuarios, intentos y contadores en SQLite (WAL) con BEGIN IMMEDIATE; la clave inicial se crea una sola vez aunque arranquen varias réplicas. | | Parcial: `tests/test_identidad_core.py::test_semilla_cargada` (repetir la carga no duplica) y `::test_auditoria_cuenta`. Pendiente: prueba con peticiones simultáneas | |
| Eventos con outbox, sin perder ni duplicar | S8 | `usuario.creado` y `sesion.sospechosa` por outbox, guardados en la misma transacción que el cambio (`sesion.sospechosa`, una sola vez al llegar al límite). Un hilo los reenvía con espera creciente (máx. 60 s) hasta recibir 2xx; la entrega puede repetirse y el receptor descarta por `id`. | | `tests/test_identidad_core.py::test_eventos_usuario_creado_y_sesion_sospechosa` | |
| Datos: réplica o decisión CAP justificada | S9 | Decisión: consistencia antes que disponibilidad (CP). Dado que esto es un servicio de autentificacion, seguridad es mas importante que accesibilidad. Una sola SQLite en el volumen `/data`, compartida por las réplicas de la misma máquina y sin réplica de datos: una rotación, un alta o un bloqueo valen para todas. Si la BD falla, `/salud/listo` da 503 y no se emiten tokens, pero los ya emitidos se siguen verificando en los demás servicios con su JWKS en caché. | | Código: `app/comun/db.py`; límite de una máquina anotado en `README.md`. Sin prueba automática | |
| Dos réplicas tras balanceador, límite 429, cortacircuitos, modo degradado | S10 | 2 réplicas tras nginx (`least_conn`, reintento en la otra si una falla). 429 por usuario (5 fallos/60 s) sin bloquear al resto, más límite por cliente (20 rps por proceso) y por IP en nginx (50 r/s). JWKS servido desde BD con cache. Cortacircuitos hacia Notificaciones (5 fallos → 30 s abierto): si no responde, seguimos emitiendo tokens y los eventos esperan en el outbox. | | `tests/test_api.py::test_limite_de_intentos_429`; `tests/test_identidad_core.py::test_429_por_usuario_sin_bloquear_a_los_demas`. Réplicas: manual, `dev/humo.sh` y `docker stop` de una. Cortacircuitos: sin prueba automática | |
| Arranque con una orden, salud y reinicio | S11 | Se encarga AWS. Especificos: `docker compose up -d --build` levanta API y balanceador. `/salud/vivo` y `/salud/listo` (comprueba la BD), `HEALTHCHECK` cada 5 s, nginx espera a que la API esté sana y `restart: unless-stopped`. La configuración va por variables de entorno, la semilla no duplica usuarios y los datos persisten en el volumen `datos`. | | `tests/test_api.py::test_salud_info_y_metricas`; `tests/test_identidad_core.py::test_semilla_cargada`, `::test_semilla_ignora_entradas_invalidas`. Reinicio: manual | |
| Analítica o cómputo por lotes | S12 | Solo contadores acumulados en `GET /v1/auditoria` (`tokens_emitidos`, `logins_fallidos`, `usuarios`). | | Contadores: `tests/test_identidad_core.py::test_auditoria_cuenta` | |
| Métricas, registros y alertas | R4 | `GET /metricas` con peticiones, errores 5xx, en curso, p50/p99 y eventos pendientes (por proceso, no sumadas entre réplicas). Registros JSON por salida estándar con `id_peticion`, que se devuelve al cliente en `X-Request-Id`. Aviso de `sesion.sospechosa` a Notificaciones. | | `tests/test_api.py::test_salud_info_y_metricas`; `tests/test_identidad_core.py::test_eventos_usuario_creado_y_sesion_sospechosa` | |
| CI en verde y prueba de caos propia | R5 | No lo utilizamos para este trabjo | |  | |

## Ensayo del 11 de diciembre.
## No hecho. Ignoramos esta parte.
| Qué nos hizo el profesor | Qué vimos en el panel | Qué falló | Qué cambiamos (commit) |
|---|---|---|---|
| | | | |

## Día 18
- Picos el dia 13 (domingo). Específicamente a las 12 y las 7. Actividad aumentada a sus alrededores. Probablemente no fue ataque, y el resto de grupos simplemente estaban haciendo pruebas finales antes del lunes. Todos a la vez.
- Pico significante el lunes a las 4. Si hubo ataque, era alli.
- Picos pequeños a las 11 y las 2 el martes, probablemente actividad aumentada por otros grupos.
- Pico muy pequeño a las 2 el miercoles.
- El jueves pico a las 11, y a las 2 de la mañana?
- Png con picos en root