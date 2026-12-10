# Ficha P06 · Hospital

**PE3 · Ciudad crítica** · Sector: Salud · Dificultad: Alta · Contrato: `contratos/P06_hospital.openapi.yaml`

## Misión

Historia clínica, ingresos, altas y camas. Comprueba la cobertura con la aseguradora antes de ingresar y le comunica ingresos y altas para que pague el siniestro.

**Vuestro reto:** Nunca dejar de atender por culpa de otro: modo degradado ante cada dependencia.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/pacientes | rol servicio | {id, nombre, poliza}: alta de paciente. |
| POST | /v1/ingresos | profesional | {paciente, motivo} → asigna cama si hay cobertura; 409 si no hay camas. |
| POST | /v1/ingresos/{id}/alta | profesional | Da el alta: libera la cama y publica alta.medica. Idempotente. |
| GET | /v1/camas | 112, inspector | Camas libres por planta (lo consulta el 112 sin parar). |
| GET | /v1/pacientes/{id}/historia | el paciente o su médico | Historia clínica. 403 para cualquier otro. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Aseguradora de salud (P07) | cobertura antes de ingresar |
| Identidad digital (P01) | tokens |
| Notificaciones (P02) | avisar al paciente |

| Os llaman | Para qué |
|---|---|
| Centro de emergencias 112 (P08) | consultar camas y asignar |

## Eventos

- **Publicáis:** `ingreso.creado`, `alta.medica`
- **Consumís:** `incidente.asignado`

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Ninguna cama asignada a dos pacientes.
- Camas ocupadas ≤ camas totales.
- La historia de un paciente solo la ven él y su médico.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `camas_totales`, `camas_ocupadas`, `ingresos`, `altas`.

## Modo degradado

Si la aseguradora no responde, se ingresa igual (urgencia) y la cobertura se comprueba después. GET /v1/camas tiene que aguantar mucha lectura (caché).

La sonda os mide con `GET /salud/listo` y `GET /v1/camas` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
