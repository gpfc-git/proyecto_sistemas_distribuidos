# Ficha P07 · Aseguradora de salud

**PE3 · Ciudad crítica** · Sector: Salud · Dificultad: Media · Contrato: `contratos/P07_aseguradora.openapi.yaml`

## Misión

Pólizas y coberturas. El hospital le pregunta antes de cada ingreso y le comunica las altas; paga el siniestro de cada ingreso al hospital a través de Pagos.

**Vuestro reto:** Contestar la cobertura rápido siempre, aunque el pago de siniestros esté atascado.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/polizas | rol servicio | {titular, plan, iban} → {poliza}. |
| GET | /v1/polizas/{id}/cobertura | hospital | ?acto=ingreso → {cubierto, copago_cent}. Tiene que contestar en < 300 ms. |
| POST | /v1/siniestros | hospital | {poliza, ingreso, importe_cent}: uno por ingreso; se paga al hospital. |
| GET | /v1/siniestros/{id} | hospital, titular | Estado del siniestro. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Pasarela de pagos (P03) | pagar siniestros al hospital |
| Identidad digital (P01) | tokens |

| Os llaman | Para qué |
|---|---|
| Hospital (P06) | cobertura antes de ingresar |

## Eventos

- **Publicáis:** `siniestro.pagado`
- **Consumís:** `ingreso.creado`, `alta.medica`

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Un siniestro por ingreso (aunque el hospital lo envíe dos veces).
- Siniestros pagados = pagos completados a su favor.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `polizas`, `siniestros`, `pagados_cent`.

## Modo degradado

La consulta de cobertura es crítica y de lectura: réplicas y caché. El pago de siniestros puede ir en diferido.

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
