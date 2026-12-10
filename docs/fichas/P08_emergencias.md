# Ficha P08 · Centro de emergencias 112

**PE3 · Ciudad crítica** · Sector: Salud · Dificultad: Media · Contrato: `contratos/P08_emergencias.openapi.yaml`

## Misión

Recibe incidentes, decide hospital y avisa. Es la pieza con menos tolerancia a la latencia: cada segundo cuenta.

**Vuestro reto:** La cola de prioridades: lo grave pasa delante aunque haya un pico de avisos leves.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/incidentes | ciudadano, servicio | {ubicacion, gravedad, descripcion} → 201 {id, estado}. Gravedad de 1 a 5. |
| GET | /v1/incidentes/{id} | quien lo creó, inspector | Estado: recibido, asignado, en_camino, cerrado. |
| GET | /v1/panel | rol inspector | Incidentes abiertos por gravedad y tiempo medio de asignación. |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Hospital (P06) | consultar camas y asignar |
| Notificaciones (P02) | avisar con prioridad alta |
| Identidad digital (P01) | tokens |

| Os llaman | Para qué |
|---|---|
| Nadie de la ciudad | Solo ciudadanos y el profesor |

## Eventos

- **Publicáis:** `incidente.asignado`
- **Consumís:** ninguno

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Todo incidente de gravedad 5 queda asignado o escalado en < 5 s.
- Ningún incidente se pierde: recibidos = asignados + pendientes + cerrados.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `recibidos`, `asignados`, `pendientes`, `cerrados`.

## Modo degradado

Si el hospital no responde, el incidente queda «recibido» y se reintenta; nunca se rechaza una emergencia (202).

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
