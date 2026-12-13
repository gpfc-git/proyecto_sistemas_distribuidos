# Interfaz entre la API y la cola, el cobro y los eventos
## RESUMEN

1. La tabla llamada `declaraciones` es la cola: `POST /v1/declaraciones` solo inserta la fila con `estado='recibida'` y responde: 202. Una réplica caída no pierde declaraciones porque nada vive en memoria.
2. Un hilo por proceso (`cola.py`) toma cada 0,5 s hasta 50 `recibida`, calcula la cuota y deja la fila `resuelta` y el evento `declaracion.resuelta` en el outbox en la misma transacción (`BEGIN IMMEDIATE`): dos réplicas nunca resuelven la misma. El cobro va en otro hilo, para que un Pagos lento no frene el cálculo.
3. Si sale a pagar, `cobro_estado='pendiente'`. El cobro (`cobro.py`) llama a `POST /v1/pagos` con `Idempotency-Key: hacienda-<id>`. Antes de llamar, la réplica reserva las filas 180 s (un lote de 20 con Pagos lento puede tardar unos 140 s) (`cobro_proximo`) para que otra no coja las mismas. Si Pagos devuelve `pendiente` o `cargado`, se guarda `pago_id` y más tarde se consulta con `GET /v1/pagos/{id}`. Si Pagos no responde, el cobro se queda como `pendiente` y se reintenta con espera de manera exponencial (2, 4, 9, hasta llegar 300 s).
4. El `iban` lo escribe el usuario, así que antes de cobrar se comprueba que el Banco nos lo ha mandado en algún movimiento a nombre del contribuyente. Si no, la declaración se acepta igual (202) y el cobro se queda `pendiente` con `cobro_error='iban sin verificar'` hasta que llegue ese movimiento. No suma intentos, así que no hace saltar la alerta. Si pasan `LIMITE_IBAN_HORAS` desde que se presentó y sigue sin verificar, pasa a `rechazado` con `cobro_error='iban_no_verificado'` (deja de contar en `cobros_pendientes`) y se manda otra vez `declaracion.resuelta` a Notificaciones con `cobro_estado: "rechazado"` y `motivo: "iban_no_verificado"` para avisar al ciudadano. Solo se avisa una vez.
5. `movimiento.registrado` se guarda en `movimientos` una vez por id de evento; sus retenciones restan de la cuota. Solo cuentan las del mismo `titular` (el `sub` del contribuyente) y del año del ejercicio, no las del `iban` que pone el usuario. Solo se aceptan los que llegan con `origen: "banco"`; los demás reciben 403 `origen_no_permitido` y dejan un aviso en el registro. Es 403 y no un 200 que lo ignore para que el id no quede como recibido: si el Banco corrige el nombre, su outbox reenvía y el movimiento entra.

## Lo que la cola necesita de la API

| Qué | Contrato |
|---|---|
| Esquema | Usar `esquema.py` (podéis añadir columnas, no quitar ni renombrar las de cola/cobro). |
| POST /v1/declaraciones | Insertar `id, contribuyente (=sub), ejercicio, ingresos_cent, iban` con `estado='recibida'` dentro de `ejecutar_idempotente(..., codigo_ok=202)`. No calcular ni llamar a nadie aquí. |
| GET /v1/declaraciones/{id} | Leer `estado`, `resultado`, `cuota_cent`, `retenciones_cent`, `importe_cent`, `cobro_estado`. |
| Situación | `movimientos.de_contribuyente(c, cid)` da los movimientos del contribuyente. |
| Analítica (S12) | Recaudación por día = `SUM(importe_cent)` de `cobro_estado='completado'` agrupado por `date(cobrado,'unixepoch')`. |
| `dominio.router` | Mantener `APIRouter(prefix="/v1", lifespan=cola.ciclo_de_vida)`: es lo que arranca la cola. |

Los endpoints que hay ahora en `dominio.py` son una versión provisional para poder probar; se tienen que sustituir

## LOS ESTADOS

| Campo | Valores |
|---|---|
| `estado` | `recibida` → `resuelta` |
| `resultado` | `a_pagar`, `a_devolver`, `cero` |
| `cobro_estado` | vacío (no se cobra), `pendiente`, `completado`, `rechazado` (409 sin saldo, pago rechazado o reembolsado, o `iban_no_verificado`). Los demás 4xx se reintentan |

## Configuración nueva (.env)

| Variable | Para qué |
|---|---|
| `HACIENDA_IBAN` | Cuenta de Hacienda en el Banco donde se abona la cuota (acordarla con P04). Sin ella, los cobros se quedan pendientes. |
| `COLA_ACTIVA` | `0` apaga el hilo (solo pruebas). |
| `ALERTA_COBROS` | Cuántos cobros atascados hacen saltar la alerta (por defecto 10). Se ve en `GET /v1/alertas` (con token de inspector) y deja un aviso en el registro. |
| `LIMITE_IBAN_HORAS` | Horas que puede estar un cobro con el iban sin verificar antes de rechazarlo (por defecto 24). |
| `ALERTA_INTENTOS` | Intentos fallidos contra Pagos para contar un cobro como atascado (por defecto 3). |

## LIMITACIONES

- Una retención que llega del Banco después de resolver la declaración no la recalcula: la cuota se queda como estaba. Sí sale en la situación del contribuyente.

## LO QUE TENEMOS Q ACORDAR CON OTROS GRUPOS

- con el grupo Banco (P04): el formato de `datos` de `movimiento.registrado`. Nosotros proponemos que sea así: `{iban, importe_cent, tipo, titular, retencion_cent?, fecha}` (`titular` tiene que ser el `sub` del ciudadano en Identidad, y `fecha` hace falta para saber el ejercicio); y las retenciones como:`tipo: "retencion"` o campo `retencion_cent`.
- con el grupo de Pagos (P03): confirmar que `POST /v1/pagos` responde `{id, estado}` cuando el cobro está hecho y que un 409 significa sin saldo. Confirmar también que Hacienda puede consultar `GET /v1/pagos/{id}` como cobrador.
- con el grupo de Notificaciones (P02): que `declaracion.resuelta` lleva en `datos`: `declaracion, destinatario, contribuyente, ejercicio, resultado, importe_cent` (sin `texto`). `destinatario` y `contribuyente` son el mismo `sub`. Si el cobro se rechaza por `iban_no_verificado`, llega otro `declaracion.resuelta` de la misma declaración con `cobro_estado` y `motivo` de más: confirmar que lo notifican.
