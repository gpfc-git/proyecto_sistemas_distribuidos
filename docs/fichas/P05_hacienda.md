# Ficha P05 · Agencia Tributaria

**PE3 · Ciudad crítica** · Sector: Finanzas · Dificultad: Media · Contrato: `contratos/P05_hacienda.openapi.yaml`

## Misión

Recibe los movimientos del Banco y las declaraciones de los ciudadanos, calcula su situación fiscal y cobra la cuota a través de Pagos. Tiene picos brutales el último día del plazo.

**Vuestro reto:** Sobrevivir al «último día del plazo»: la carga más alta de la ciudad, sin perder ni una declaración.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/declaraciones | ciudadano | {ejercicio, ingresos_cent, iban} → 202; calcula la cuota en segundo plano y, si sale a pagar, la cobra. |
| GET | /v1/declaraciones/{id} | ciudadano | Estado y resultado (a pagar o a devolver). |
| GET | /v1/contribuyentes/{id}/situacion | ciudadano, inspector | Movimientos recibidos y declaraciones. |
| GET | /v1/analitica/recaudacion | rol inspector | Recaudación agregada por día (cómputo por lotes, S12). |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Pasarela de pagos (P03) | cobrar la cuota de las declaraciones a pagar |
| Identidad digital (P01) | tokens |
| Notificaciones (P02) | avisar del resultado |

| Os llaman | Para qué |
|---|---|
| Banco (P04) | comunicar movimientos y retenciones (evento) |

## Eventos

- **Publicáis:** `declaracion.resuelta`
- **Consumís:** `movimiento.registrado`

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Una declaración repetida con la misma clave cuenta una vez y se cobra una vez.
- Los movimientos de un contribuyente coinciden con los eventos recibidos del Banco.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `declaraciones`, `resueltas`, `movimientos_recibidos`, `cobros_pendientes`.

## Modo degradado

Cola para absorber el pico del último día: la API responde 202 enseguida y el cálculo y el cobro se hacen a su ritmo. Si Pagos cae, el cobro queda pendiente.

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
