# Interfaz entre la API (Lucas) y la cola, el cobro y los eventos (Marcos)

## Plan de Marcos (resumen)

1. La tabla `declaraciones` es la cola: `POST /v1/declaraciones` solo inserta la fila con `estado='recibida'` y responde 202. Nada vive en memoria, así que una réplica caída no pierde declaraciones.
2. Un hilo por proceso (`app/src/07-Agencia-tributaria/cola.py`) toma cada 0,5 s hasta 50 `recibida`, calcula la cuota y deja la fila `resuelta` y el evento `declaracion.resuelta` en el outbox en la misma transacción (`BEGIN IMMEDIATE`): dos réplicas nunca resuelven la misma.
3. Si sale a pagar, `cobro_estado='pendiente'`. El cobro (`app/src/07-Agencia-tributaria/cobro.py`) llama a `POST /v1/pagos` con `Idempotency-Key: hacienda-<id>`. Si Pagos no responde, el cobro sigue `pendiente` y se reintenta con espera exponencial (2, 4, 8… hasta 300 s).
4. `movimiento.registrado` se guarda en `movimientos` una vez por id de evento; sus retenciones restan de la cuota.

## Lo que la cola necesita de la API (Lucas)

| Qué | Contrato |
|---|---|
| Esquema | Usar `app/src/07-Agencia-tributaria/esquema.py` (podéis añadir columnas, no quitar ni renombrar las de cola/cobro). |
| POST /v1/declaraciones | Insertar `id, contribuyente (=sub), ejercicio, ingresos_cent, iban` con `estado='recibida'` dentro de `ejecutar_idempotente(..., codigo_ok=202)`. No calcular ni llamar a nadie aquí. |
| GET /v1/declaraciones/{id} | Leer `estado`, `resultado`, `cuota_cent`, `retenciones_cent`, `importe_cent`, `cobro_estado`. |
| Situación | `movimientos.de_contribuyente(c, cid)` da los movimientos del contribuyente. |
| Analítica (S12) | Recaudación por día = `SUM(importe_cent)` de `cobro_estado='completado'` agrupado por `date(cobrado,'unixepoch')`. |
| `dominio.router` | Mantener `APIRouter(prefix="/v1", lifespan=cola.ciclo_de_vida)`: es lo que arranca la cola. |

Los endpoints que hay ahora en `app/src/07-Agencia-tributaria/dominio.py` son una versión provisional para poder probar; Lucas los sustituye.

## Estados

| Campo | Valores |
|---|---|
| `estado` | `recibida` → `resuelta` |
| `resultado` | `a_pagar`, `a_devolver`, `cero` |
| `cobro_estado` | vacío (no se cobra), `pendiente`, `completado`, `rechazado` (4xx de Pagos, p. ej. sin saldo) |

## Configuración nueva (.env)

| Variable | Para qué |
|---|---|
| `HACIENDA_IBAN` | Cuenta de Hacienda en el Banco donde se abona la cuota (acordarla con P04). Sin ella, los cobros se quedan pendientes. |
| `COLA_ACTIVA` | `0` apaga el hilo (solo pruebas). |

## Pendiente de acordar con otros grupos

- Banco (P04): formato de `datos` de `movimiento.registrado`. Proponemos `{iban, importe_cent, tipo, titular?, retencion_cent?, fecha?}`; las retenciones como `tipo: "retencion"` o campo `retencion_cent`.
- Pagos (P03): confirmar que `POST /v1/pagos` responde `{id, estado}` cuando el cobro está hecho y que un 409 significa sin saldo.
- Notificaciones (P02): `declaracion.resuelta` lleva `destinatario` y `texto` en `datos`.
