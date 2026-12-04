# Ficha P02 · Notificaciones

**PE3 · Ciudad crítica** · Sector: Transversal · Dificultad: Media · Contrato: `contratos/P02_notificaciones.openapi.yaml`

## Misión

Envía avisos (SMS, correo y push simulados) a ciudadanos y profesionales en nombre de los demás servicios. Acepta rápido y entrega después, de forma asíncrona.

**Vuestro reto:** Absorber picos de miles de avisos sin que la API se ralentice, con prioridades.

## Endpoints de vuestro dominio

| Método | Ruta | Quién llama | Qué hace |
|---|---|---|---|
| POST | /v1/notificaciones | rol servicio | {destinatario, canal, texto, prioridad} → 202 {id, estado: en_cola}. |
| GET | /v1/notificaciones/{id} | emisor | Estado: en_cola, enviada, fallida, con intentos. |
| GET | /v1/buzon/{usuario} | el propio usuario | Lo que se ha «entregado» a ese usuario (simula su móvil). |

Además, el contrato común (salud, info, métricas, auditoría y eventos): ya viene hecho en la plantilla.

## Dependencias

| Llamáis a | Para qué |
|---|---|
| Identidad digital (P01) | verificar tokens (JWKS) |

| Os llaman | Para qué |
|---|---|
| Identidad digital (P01) | avisar de inicios de sesión sospechosos (evento) |
| Pasarela de pagos (P03) | avisar al pagador |
| Banco (P04) | avisar al titular |
| Agencia Tributaria (P05) | avisar del resultado |
| Hospital (P06) | avisar al paciente |
| Centro de emergencias 112 (P08) | avisar con prioridad alta |

## Eventos

- **Publicáis:** `notificacion.enviada`, `notificacion.fallida`
- **Consumís:** `sesion.sospechosa`, `pago.rechazado`, `incidente.asignado`, `declaracion.resuelta`

Todos con el formato común `{id, tipo, origen, fecha, datos}`, por `POST /v1/eventos` del destino, con outbox y reintentos. Un id repetido se ignora.

## Integridad: lo que el profesor comprobará

- Cada notificación se entrega como mucho una vez al buzón.
- Las de prioridad alta (112, fraude) se entregan antes que las normales aunque haya cola.

Vuestro `GET /v1/auditoria` (rol inspector) tiene que devolver, como mínimo: `aceptadas`, `entregadas`, `fallidas`, `en_cola`.

## Modo degradado

Una cola interna con trabajadores separada de la API: si llega un pico, la API responde 202 igual y la cola crece. Prioridades.

La sonda os mide con `GET /salud/listo` y `GET /salud/listo` cada 2 segundos.

## Por dónde empezar

1. Clonad la plantilla, poned `SERVICIO` y `PAREJA` en `.env` y arrancad con la identidad falsa.
2. Sustituid el ejemplo de `app/dominio.py` por vuestros endpoints, con su tabla en `ESQUEMA` y sus pruebas en `tests/`.
3. Rellenad `auditoria()` con los campos de arriba y `DEPENDENCIAS` con los servicios a los que llamáis.
4. Para cada dependencia, decidid qué hacéis si no responde (modo degradado) y probadlo parando la identidad falsa o un servicio simulado.
5. Hablad con los grupos de vuestras dependencias: el contrato es fijo, pero los datos de prueba los acordáis vosotros.
6. Antes del 11: desplegado en vuestra máquina y `EVIDENCIAS.md` con los primeros hitos.
