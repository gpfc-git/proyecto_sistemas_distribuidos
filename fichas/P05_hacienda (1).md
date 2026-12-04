# Ficha P01 · Identidad digital

**PE3 · Ciudad crítica** · Sector: Transversal · Dificultad: Alta · Contrato: `contratos/P01_identidad.openapi.yaml`

## Misión

Emite y valida las identidades de toda la ciudad: ciudadanos, profesionales y servicios. Si cae, nadie puede iniciar sesión, pero los tokens ya emitidos deben seguir valiendo en todas partes. Al arrancar carga el fichero de usuarios semilla del profesor (cuentas de servicio de los 8 grupos y el inspector).

**Vuestro reto:** Ser la pieza más estable de la ciudad: si caes, demuestra que los demás siguen atendiendo con su caché de claves.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/tokens | todos | {usuario, clave} → {token, expira_en}. Token RS256 de 15 min con sub, rol y servicio. |
| GET | /.well-known/jwks.json | todos | Claves públicas para verificar tokens. Cabecera Cache-Control: max-age=600. |
| POST | /v1/usuarios | rol servicio o inspector | {id, nombre, rol, clave}: alta de ciudadano o profesional. Claves guardadas con hash (bcrypt o scrypt). |
| GET | /v1/usuarios/{id} | rol servicio | Datos públicos del usuario (sin la clave). |
| POST | /v1/claves/rotacion | rol inspector | Genera una clave nueva; la anterior sigue publicada 15 min. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Notificaciones (P02) | avisar de inicios de sesión sospechosos (evento) |

| Os llaman | Para qué |
|---|---|
| Notificaciones (P02) | verificar tokens (JWKS) |
| Pasarela de pagos (P03) | tokens |
| Banco (P04) | tokens |
| Agencia Tributaria (P05) | tokens |
| Hospital (P06) | tokens |
| Aseguradora de salud (P07) | tokens |
| Centro de emergencias 112 (P08) | tokens |

## Eventos

- **Publicáis:** `usuario.creado`, `sesion.sospechosa`
- **Consumís:** ninguno

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Ningún token con clave incorrecta.
- Un token caducado o con firma no válida da 401 en todos los servicios.
- Tras una rotación, los tokens firmados con la clave anterior siguen siendo válidos 15 min.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `tokens_emitidos`, `logins_fallidos`, `usuarios`.

## Modo degradado

Eres la dependencia de todos: varias réplicas, sin estado en memoria y el JWKS servido con caché. Frena los intentos fallidos por usuario (429) sin bloquear al resto.

La sonda os mide con `GET /salud/listo` y `GET /.well-known/jwks.json` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
