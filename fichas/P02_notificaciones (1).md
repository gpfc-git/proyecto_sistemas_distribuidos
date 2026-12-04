# Ficha P03 · Pasarela de pagos

**PE3 · Ciudad crítica** · Sector: Finanzas · Dificultad: Alta · Contrato: `contratos/P03_pagos.openapi.yaml`

## Misión

Cobra a ciudadanos en nombre de servicios y comercios (Hacienda, la aseguradora…): carga en la cuenta del pagador y abona en la del cobrador, las dos en el Banco. Es una saga con compensación.

**Vuestro reto:** Que ninguna caída a mitad de saga deje dinero cobrado y no abonado.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/pagos | rol servicio | {pagador_iban, cobrador_iban, importe_cent, concepto} → 201 {id, estado}. |
| GET | /v1/pagos/{id} | pagador o cobrador | Estado: pendiente, cargado, completado, rechazado, reembolsado. |
| POST | /v1/pagos/{id}/reembolso | cobrador | Devuelve el importe (compensación). Idempotente. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Banco (P04) | cargar al pagador y abonar al cobrador |
| Identidad digital (P01) | tokens |
| Notificaciones (P02) | avisar al pagador |

| Os llaman | Para qué |
|---|---|
| Agencia Tributaria (P05) | cobrar la cuota de las declaraciones a pagar |
| Aseguradora de salud (P07) | pagar siniestros al hospital |

## Eventos

- **Publicáis:** `pago.completado`, `pago.rechazado`, `pago.reembolsado`
- **Consumís:** ninguno

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Para cada pago completado: un cargo y un abono del mismo importe.
- Un pago rechazado no deja cargos sin compensar.
- Ningún pago se cobra dos veces aunque se reintente.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `completados`, `rechazados`, `importe_completado_cent`, `pendientes`.

## Modo degradado

Si el Banco no responde, el pago queda pendiente y se reintenta con la misma Idempotency-Key; si al final falla el abono, se compensa el cargo.

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
