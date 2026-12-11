# Acuerdos · P04 · Banco

Lo pactado con los grupos de los que depende el banco. Sirve de evidencia en la defensa.

**Estado:** ✅ acordado · ❌ pendiente

> Aquí no van claves ni contraseñas: van en el `.env`, fuera de Git.

_Última actualización: 11 de diciembre de 2026_

---

## P01 · Identidad

| Tema | Acuerdo | Estado |
|---|---|---|
| Nuestra cuenta de servicio | `servicio-banco`, rol `servicio`. Clave en el `.env` (`SERVICIO_CLAVE`) | ✅ |
| Pedir el token | `POST /v1/tokens {usuario, clave}` | ✅ |
| Token | RS256, 15 min, con `sub` y `rol` | ❌ Confirmar que lo emiten así |
| `sub` de los ciudadanos | Es el `titular` de nuestras cuentas | ✅ |

---

## P02 · Notificaciones

Les llamamos con `POST /v1/notificaciones` para avisar al titular de cada movimiento.

| Tema | Acuerdo | Estado |
|---|---|---|
| Autenticación | Token de `servicio-banco`, rol `servicio` | ✅ |
| `destinatario` | Titular de la cuenta = `sub` de Identidad | ✅ |
| `canal` | `push` | ✅ |
| `prioridad` | `normal` | ✅ |
| `texto` | Menos de 200 caracteres | ✅ |
| `Idempotency-Key` | `banco-{id_movimiento}-{sentido}`: una por aviso, la misma en los reintentos | ✅ |
| Reintentos | Cuerpo idéntico (mismo texto, sin horas). Misma clave y otro cuerpo → 409 | ✅ |
| Respuesta | 202 `{id, estado: "en_cola"}` | ✅ |
| Seguimiento | `GET /v1/notificaciones/{id}` con el mismo token | ✅ |

---

## P03 · Pagos

Nos llaman a `POST /v1/cargos` y `POST /v1/abonos`.

| Tema | Acuerdo | Estado |
|---|---|---|
| Quién llama | `servicio-pagos` (solo este sub) | ✅ |
| Cuerpo | `{iban, importe_cent, pago}` | ✅ |
| `Idempotency-Key` | `{pago_id}:{paso}`, la misma en los reintentos | ✅ |
| Respuestas | 201 hecho · 409 sin saldo · 404 la cuenta no existe | ✅ |
| Otras respuestas | Cualquier otro código lo tratan como «no sé» y reintentan con la misma clave | ✅ |
| Cuenta puente | El cargo pasa el dinero a `ES00BANC0000PUENTEPAGOS`; el abono lo saca de ella | ✅ |
| Compensación y reembolso | Abonos con el mismo `pago` que el cargo | ✅ |
| Abono sin cargo previo | **409** `{"error": "sin_cargo_previo"}`. También si lo abonado con ese `pago` superaría lo cargado. Es definitivo: no se reintenta | ✅ Decidido; falta comunicárselo |

---

## P05 · Hacienda

Les mandamos `movimiento.registrado` por `POST /v1/eventos`, con outbox y reintentos.

**`datos` del evento**

| Campo | Qué es |
|---|---|
| `iban` | Cuenta afectada |
| `titular` | `sub` de Identidad del dueño de la cuenta |
| `tipo` | `deposito`, `transferencia`, `cargo` o `abono` |
| `importe_cent` | Entero, en céntimos |
| `fecha` | ISO 8601 |
| `movimiento` | Nuestro id del movimiento (opcional) |
| `sentido` | `entrada` o `salida` (opcional) |

| Tema | Acuerdo | Estado |
|---|---|---|
| Formato de `datos` | El de la tabla | ✅ |
| Transacción | El evento se guarda en la misma transacción que el movimiento | ✅ |
| Reintentos | Un id de evento repetido se ignora | ✅ |
| Eventos por movimiento | Uno por cuenta afectada: transferencia → 2 (salida y entrada), **cada uno con su propio id de evento** aunque compartan `movimiento`. Con el mismo id descartan el segundo | ✅ |
| Campos obligatorios | `iban`, `titular`, `importe_cent` y `fecha` | ✅ |
| Autenticación | Aceptan cualquier token con rol `servicio`: vale `servicio-banco` | ✅ |
| Su cuenta en el banco | La abrimos nosotros con titular `servicio-hacienda` y les pasamos el IBAN (lo ponen en su `.env` como `HACIENDA_IBAN`) | ✅ |

---

## Pendiente

- [ ] **P01:** tokens con `sub` y `rol`
- [ ] **P03:** comunicarles el 409 `sin_cargo_previo` en abonos
- [ ] **P05:** abrir su cuenta (titular `servicio-hacienda`) en el banco desplegado y pasarles el IBAN
- [ ] **Todos:** URLs en `ciudad.json`
