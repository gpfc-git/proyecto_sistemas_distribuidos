# Ficha P04 · Banco

**PE3 · Ciudad crítica** · Sector: Finanzas · Dificultad: Alta · Contrato: `contratos/P04_banco.openapi.yaml`

## Misión

El banco de la ciudad: cuentas, saldos y transferencias entre sus clientes. Pagos le pide cargos y abonos y comunica a Hacienda cada movimiento. El dinero solo entra por depósitos registrados: todo lo demás lo mueve de una cuenta a otra.

**Vuestro reto:** Conservar el dinero: después de todas las pruebas, cada céntimo tiene que cuadrar.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/cuentas | rol servicio | {titular}: abre cuenta con saldo 0 → {iban}. |
| GET | /v1/cuentas/{iban} | titular, inspector | Saldo y últimos movimientos. |
| POST | /v1/depositos | rol servicio o inspector | {iban, importe_cent}: entrada de dinero en la ciudad (efectivo). |
| POST | /v1/transferencias | titular | {origen, destino, importe_cent}: entre dos cuentas del Banco. 409 si no hay saldo. |
| POST | /v1/cargos | pagos | {iban, importe_cent, pago}: carga una cuenta. 409 si no hay saldo. |
| POST | /v1/abonos | pagos | {iban, importe_cent, pago}: abona una cuenta. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Agencia Tributaria (P05) | comunicar movimientos y retenciones (evento) |
| Identidad digital (P01) | tokens |
| Notificaciones (P02) | avisar al titular |

| Os llaman | Para qué |
|---|---|
| Pasarela de pagos (P03) | cargar al pagador y abonar al cobrador |

## Eventos

- **Publicáis:** `movimiento.registrado`
- **Consumís:** ninguno

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Ningún saldo negativo.
- Suma de todos los saldos = total depositado (las transferencias, cargos y abonos solo mueven dinero).
- Una transferencia o un cargo repetido con la misma clave mueve el dinero una sola vez.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `suma_saldos_cent`, `total_depositado_cent`, `cuentas`, `transferencias`.

## Modo degradado

Si Hacienda no responde, los eventos esperan en el outbox: las transferencias siguen funcionando.

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
