# PE3 · Ciudad crítica · P04 Banco · Plan por sprints

**Equipo:** 2 personas · **Entrega:** viernes 18 de diciembre, 9:00 · **Defensa:** viernes 18 (S13)

## Nuestro servicio en una mirada

- **Misión:** cuentas, saldos y transferencias. El dinero solo entra por depósitos; todo lo demás lo mueve de una cuenta a otra.
- **Reto:** después de todas las pruebas, cada céntimo tiene que cuadrar.
- **Endpoints:** `POST /v1/cuentas` · `GET /v1/cuentas/{iban}` · `POST /v1/depositos` · `POST /v1/transferencias` · `POST /v1/cargos` · `POST /v1/abonos`
- **Llamamos a:** Hacienda P05 (evento `movimiento.registrado`), Identidad P01 (tokens), Notificaciones P02 (avisar al titular)
- **Nos llama:** Pagos P03 (cargos y abonos)
- **Invariantes:** ningún saldo negativo · suma de saldos = total depositado · cargo o transferencia con la misma clave mueve el dinero una sola vez
- **Auditoría mínima:** `suma_saldos_cent`, `total_depositado_cent`, `cuentas`, `transferencias`
- **Modo degradado:** si Hacienda no responde, los eventos esperan en el outbox y las transferencias siguen funcionando

## Reparto de roles

El reparto es por funcionalidades completas, no por capas: cada uno programa una parte del dinero **y** una parte de la plataforma. Así los dos tenéis código de dominio y de infraestructura que defender.

| Rol | Quién | Dominio | Plataforma | Hitos |
|---|---|---|---|---|
| **A · Cuentas y transferencias** | Miguel | Esquema, cuentas, depósitos, transferencias, concurrencia, auditoría, analítica | CI, SQLite bajo 2 réplicas, límite 429 y carga, caos en CI | S3/S4, S5/S6, S10, S12, R5 |
| **B · Pagos, eventos e infraestructura** | Carlos | Cargos, abonos, idempotencia, outbox a Hacienda, avisos a Notificaciones | Despliegue, Compose y réplicas, copias de seguridad, métricas y panel | S2/S7, S8, S9, S11, R4 |

Cada uno escribe las pruebas de lo que programa y revisa el código del otro: la defensa es individual y os pueden preguntar por cualquier línea.

## Carga de trabajo

| Sprint | A | B |
|---|---|---|
| 0 · Arranque | 5 tareas | 5 tareas |
| 1 · Dominio y despliegue | 8 tareas | 8 tareas |
| 2 · Ensayo | 2 + comunes | 2 + comunes |
| 3 · Arreglos e hitos | 4 tareas | 4 tareas |
| 4 · Ventana y defensa | 4 tareas | 4 tareas |
| Hitos | 5 | 5 |
| Diapositivas | 10 | 10 |

## Calendario

| Sprint | Fechas | Objetivo |
|---|---|---|
| 0 · Arranque | mar 8 – mié 9 | Plantilla en verde, esquema decidido y acuerdos con P01, P02, P03 y P05 |
| 1 · Dominio y despliegue | mié 9 – jue 10 | Los 6 endpoints, invariantes y outbox, desplegados antes del ensayo |
| 2 · Ensayo | vie 11 | Ver qué se rompe (y si el dinero cuadra) y documentarlo |
| 3 · Arreglos e hitos restantes | sáb 12 – dom 13 | Los 10 hitos cerrados |
| 4 · Ventana sin aviso y defensa | lun 14 – jue 17 | Servicio estable, evidencias y diapositivas listas |
| 5 · Entrega | vie 18 | Entregar y defender |

---

## Sprint 0 · Arranque (mar 8 – mié 9)

**Objetivo:** plantilla funcionando, modelo de datos decidido y datos de prueba acordados.

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [x] | `.env` con `SERVICIO=banco` y `PAREJA=P04`; arrancar con la identidad falsa y pasar las 8 pruebas, cada uno en su portátil | 8 dic | `docker compose --profile dev up -d --build` · `pytest` |

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [x] | Repo de GitHub privado con el profesor invitado | 8 dic | Revisad que `gpfc-git/proyecto_sistemas_distribuidos` sea privado |
| [x] | Diseñar el `ESQUEMA`: `cuentas` (iban, titular, saldo_cent) y `movimientos` como libro (id, tipo, iban_origen, iban_destino, importe_cent, pago, fecha) | 9 dic | Con un libro de movimientos, la auditoría y la analítica salen solas. Repasadlo juntos: B también lo usa |
| [x] | Formato del IBAN: único y sintético (p. ej. `ES00BANC` + contador o uuid) | 9 dic | Nada de IBAN reales |
| [x] | **Con P01 Identidad:** formato del `sub` de los ciudadanos (será el `titular`) y nombre de las cuentas de servicio (pagos, hacienda…) | 9 dic | |
| [x] | **Con P02 Notificaciones:** formato de `destinatario` y canal en `POST /v1/notificaciones` | 9 dic | Pasádselo a B, que hace los avisos |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| — | ~~Comprobar que la clave SSH (.pub) y las reglas firmadas llegaron al profesor~~ | 8 dic | No aplica: la máquina es nuestra |
| [x] | **Con P03 Pagos:** cómo usan `pago`, qué Idempotency-Key mandan en cargo y abono y cómo compensan un cargo si falla el abono | 9 dic | Es lo que más afecta a que el dinero cuadre |
| [x] | **Con P05 Hacienda:** qué campos espera en `datos` de `movimiento.registrado` (titular/contribuyente, tipo, importe, iban, fecha) | 9 dic | Su invariante: sus movimientos = vuestros eventos |
| [x] | Rellenar `DEPENDENCIAS = ["hacienda", "identidad", "notificaciones"]`, `/info` y la cabecera de `EVIDENCIAS.md` | 9 dic | |
| [x] | Crear `ACUERDOS.md` en el repo con todo lo pactado con los cuatro grupos | 9 dic | Sirve de evidencia en la defensa |

**Hecho cuando:** las 8 pruebas pasan a los dos, el esquema está escrito y los acuerdos apuntados.

---

## Sprint 1 · Dominio y despliegue (mié 9 – jue 10)

**Objetivo:** el banco completo, con invariantes protegidos, y desplegado antes del ensayo del viernes.

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [x] | `POST /v1/cuentas` (rol servicio): `{titular}` → cuenta con saldo 0 → 201 `{iban}` | 9 dic | S3/S4 · con Idempotency-Key: misma clave no abre dos cuentas |
| [x] | `GET /v1/cuentas/{iban}`: saldo y últimos movimientos; solo el titular o el inspector (otro → 403, no existe → 404) | 9 dic | Sin estado en memoria: todo de la BD |
| [x] | `POST /v1/depositos` (servicio o inspector): suma al saldo y a `total_depositado` | 9 dic | Única forma de crear dinero |
| [x] | `POST /v1/transferencias` (titular): origen del titular (si no, 403); origen = destino → 400; sin saldo → 409 | 10 dic | Débito y crédito en **una sola transacción** |
| [x] | Concurrencia: `BEGIN IMMEDIATE` y comprobar el saldo dentro de la transacción (`UPDATE … WHERE saldo_cent >= ?`), con prueba | 10 dic | S5/S6 · 50 transferencias simultáneas desde una cuenta con saldo para 10 → solo 10 pasan |
| [x] | `GET /v1/auditoria` (inspector): `suma_saldos_cent`, `total_depositado_cent`, `cuentas`, `transferencias` (+ `cargos`, `abonos`, `saldos_negativos`) | 10 dic | Integridad = 15 % |
| [x] | `PRAGMA journal_mode=WAL` y `busy_timeout` para reducir las esperas por escritura | 10 dic | Si no, errores 500 bajo carga |
| [x] | CI en verde en GitHub Actions en cada push y la insignia en el README | 10 dic | R5 (parte) |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [x] | `POST /v1/cargos` (rol `servicio` y `sub` igual a `servicio-pagos`): sin saldo → 409 | 9 dic | Usa el mismo patrón de `UPDATE … WHERE saldo_cent >= ?` que A |
| [x] | `POST /v1/abonos` (rol `servicio` y `sub` igual a `servicio-pagos`) | 10 dic | Según lo acordado con P03: si un abono puede ir sin cargo previo, crea dinero y rompe «suma = depositado» |
| [x] | Idempotency-Key en los POST de dinero (`ejecutar_idempotente`); misma clave con otro cuerpo → 409, con prueba | 10 dic | S2/S7 · repetir un cargo o una transferencia mueve el dinero una vez |
| [x] | Publicar `movimiento.registrado` a Hacienda con el outbox, **en la misma transacción** que cada movimiento (también los de A) | 10 dic | S8 · si Hacienda cae, el evento espera y la transferencia sigue |
| [x] | Avisar al titular por Notificaciones con `cliente.py` (plazo 2 s, reintentos, cortacircuitos) **fuera** de la transacción del dinero, o por el outbox | 10 dic | Si Notificaciones cae, el dinero se mueve igual: nunca 503 por un aviso |
| [x] | Entrar por SSH a la máquina, clonar, `.env` fuera de Git, `docker compose up -d --build` | 10 dic | Máquinas disponibles desde el miércoles 9 |
| [x] | URLs reales de `ciudad.json` y prueba de un evento real a Hacienda y un aviso real a Notificaciones | 10 dic | Solo llamadas según el contrato: nada de carga ni caos contra otros grupos |
| [x] | 2 réplicas tras nginx sobre el mismo SQLite (volumen), healthchecks y reinicio automático | 10 dic | S11 · `docker compose ps`: todo sano |

**Hecho cuando:** el banco responde en vuestra máquina, `/v1/auditoria` cuadra tras una prueba manual con Pagos y el CI está en verde.

---

## Sprint 2 · Ensayo (vie 11)

> El 11/12 fue una revisión del profesor en clase, sin sonda ni ataque: ver «Ensayo del 11 de diciembre» en [EVIDENCIAS.md](EVIDENCIAS.md). Las tareas de ataque y sonda que no se realizaron ese día quedan sin marcar. Las pruebas propias posteriores figuran por separado.

**Objetivo:** aprender qué se rompe (no cuenta para la nota).

| ✔ | Tarea | Quién | Notas |
|---|---|---|---|
| [x] | Asistir a la revisión del profesor y documentar los acuerdos | A + B | Revisión documentada en la diapositiva 16 |
| [ ] | Al acabar, pedir `/v1/auditoria`: ¿suma de saldos = total depositado?, ¿algún saldo negativo? | A | Si no cuadra, buscar el movimiento en el libro |
| [ ] | Revisar p99, errores y 429 en el panel durante la carga | A | |
| [ ] | ¿Llegaron a Hacienda todos los eventos? Comparar con sus `movimientos_recibidos` y mirar el outbox | B | |
| [ ] | ¿Cuadran nuestros cargos y abonos con los pagos de P03? | B | |
| [ ] | Leer el informe de la sonda y apuntar los fallos en `EVIDENCIAS.md` | A + B | Tabla «Ensayo del 11 de diciembre» |
| [x] | Repartir las tareas pendientes de la revisión y cerrar el sprint | A + B | |

---

## Sprint 3 · Arreglos e hitos restantes (sáb 12 – dom 13)

**Objetivo:** arreglar lo del ensayo y cerrar los 10 hitos.

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [x] | Arreglar los fallos de su parte, con un commit por arreglo | 13 dic | |
| [x] | Analítica por lotes sobre el libro de movimientos: volumen por hora, top cuentas, importe medio, comprobación de cuadre | 13 dic | S12 · un endpoint (p. ej. `GET /v1/analitica`, ruta nueva permitida) |
| [x] | Límite 429 con Retry-After y prueba de carga **en local** para encontrar el techo | 13 dic | S10 · contra la ciudad solo prueba el profesor |
| [x] | Una prueba de caos propia en el CI (p. ej. matar una réplica a mitad de transferencias y comprobar que la auditoría cuadra) | 13 dic | R5 |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [x] | Arreglar los fallos de su parte, con un commit por arreglo | 13 dic | |
| [x] | Copia de seguridad periódica del SQLite y decisión CAP justificada (un banco elige consistencia: mejor 503 que un saldo mal) | 13 dic | S9 · probar qué pasa si se pierde la base de datos y cómo se restaura |
| [x] | Prueba de caída de Hacienda: los eventos se quedan en el outbox y se entregan al volver | 13 dic | S8/S10 · evidencia del modo degradado |
| [x] | Métricas RED, registros JSON con `X-Request-Id`, panel y una alerta (p. ej. outbox con más de N pendientes, o p99 > 1 s) | 13 dic | R4 · es el panel del caos en directo |

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [x] | Identificar las pruebas de cada hito | 13 dic | Commits y fuentes en EVIDENCIAS.md. Las etiquetas de entrega se gestionan aparte. |

**Hecho cuando:** los 10 hitos tienen commit o etiqueta y prueba.

---

## Sprint 4 · Ventana sin aviso y defensa (lun 14 – jue 17)

**Objetivo:** el banco aguanta la ventana de ataque, el dinero cuadra y la entrega queda lista.

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Vigilar el panel durante la ventana por turnos, capturar el ataque y desplegar sin cortes | 14–17 dic | Una hora, de lunes a jueves, entre 9:00 y 21:00 |
| [ ] | `EVIDENCIAS.md`: cada uno sus 5 hitos con commit, prueba y captura | 16 dic | Hitos y evidencias = 30 % |
| [x] | Diapositivas 20 × 20: cada uno sus 10 (ver reparto abajo) | 16 dic | |
| [x] | Ensayar la defensa cronometrada (6 min 40 s) y preguntaros el código el uno al otro | 17 dic | Defensa individual: cada uno explica cualquier línea |

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Revisar `/v1/auditoria` tras la ronda del profesor | 14–17 dic | |
| [ ] | Números reales de la sonda para las diapositivas (disponibilidad, p99, peor caída) | 17 dic | Solo capturas y números reales |
| [x] | Contrato OpenAPI actualizado con `/v1/analitica` y lo que hayáis añadido | 17 dic | Integrado en `main` por la PR 128. Incluye analítica y alertas. |
| [ ] | PDF de las diapositivas a Blackboard | 17 dic | Límite: vie 18, 9:00 |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [x] | Banco desplegado y estable **antes de las 9:00 del lunes 14** | 14 dic | Desde aquí la sonda cuenta (resiliencia = 35 %) |
| [x] | Revisar cada día que el outbox está vacío y Hacienda cuadra | 14–17 dic | |
| [x] | [QR del panel público](evidencias/QR-panel.svg) para la diapositiva 13 | 16 dic | La clase usa el banco en directo |
| [ ] | Etiqueta `e04-pe3-final` (el repo es compartido: `pe3-final` a secas chocaría con otros equipos) y push (mejor el jueves por la noche) | 17 dic | Límite: vie 18, 9:00 |

### Reparto de diapositivas (10 + 10)

Cada uno presenta los hitos que ha programado.

| Diapositiva | Contenido | Quién |
|---|---|---|
| 1 | El banco en la ciudad: misión | A |
| 2 | Dependencias: P01, P02, P03, P05 | B |
| 3 | S2/S7 · Idempotencia: repetir un cargo no duplica | B |
| 4 | S3/S4/S7 · API según el contrato | A |
| 5 | S5/S6 · Concurrencia: el saldo nunca baja de 0 | A |
| 6 | S8 · Outbox a Hacienda | B |
| 7 | S9 · Copia de seguridad y decisión CAP | B |
| 8 | S10 · Réplicas, 429 y modo degradado | A |
| 9 | S11 · Compose, salud y reinicio | B |
| 10 | S12 · Analítica | A |
| 11 | R4 · Métricas, registros y alerta | B |
| 12 | R5 · CI y caos propio | A |
| 13 | Código QR: la clase usa el banco | B |
| 14 | Caos en directo (1) | A |
| 15 | Caos en directo (2) | B |
| 16 | El ensayo del 11: qué falló y qué cambiamos | A |
| 17 | La ventana sin aviso | B |
| 18 | Números de la sonda | A |
| 19 | Integridad: el dinero cuadra | B |
| 20 | Lo que haríamos distinto | A |

A: 1, 4, 5, 8, 10, 12, 14, 16, 18, 20 · B: 2, 3, 6, 7, 9, 11, 13, 15, 17, 19. Al alternar, ninguno habla más de 1 min 40 s seguido.

---

## Sprint 5 · Entrega (vie 18)

El [panel público](panel/README.md) abre el resumen del libro activo. La pestaña Relevos identifica al servidor y Desglose separa las sondas de las llamadas a la API. Las capturas C5 y C7 están en [EVIDENCIAS.md](EVIDENCIAS.md).

El 18/12 corregimos la contención entre pagos y colas. En [cinco ensayos S10 aislados](evidencias/S10-concurrente.txt) hubo 192 peticiones sin errores 5xx. El despliegue en ambos equipos tuvo una interrupción al recrear las dos réplicas de EVO. Las 12 respuestas 502 fueron de monitorización.

El PDF preparado y las mediciones del equipo no acreditan la entrega en Blackboard ni el resultado de la sonda docente.

| ✔ | Tarea | Quién | Notas |
|---|---|---|---|
| [ ] | Comprobar antes de las 9:00: etiqueta `e04-pe3-final`, `EVIDENCIAS.md` y PDF en Blackboard | A + B | |
| [ ] | Banco en marcha y panel abierto | A + B | El profesor tira algo en directo |
| [ ] | Defensa: 20 × 20 s y 3 min de preguntas | A + B | |

---

## Riesgos del banco (a vigilar)

| Riesgo | Qué lo rompe | Cómo evitarlo | Quién |
|---|---|---|---|
| Saldo negativo | Dos cargos o transferencias simultáneos que leen el mismo saldo | Comprobar y descontar dentro de `BEGIN IMMEDIATE` | A (y B en cargos) |
| Suma ≠ depositado | Una transferencia a medias por una réplica muerta, o un abono sin cargo | Débito + crédito + evento en la misma transacción; regla de abonos acordada con P03 | A + B |
| Dinero movido dos veces | Pagos reintenta un cargo tras un timeout | Idempotency-Key en los POST de dinero | B |
| Hacienda no cuadra | Eventos perdidos o duplicados | Outbox + ids de evento únicos y estables | B |
| «database is locked» bajo carga | 2 réplicas sobre el mismo SQLite | WAL + `busy_timeout` + transacciones cortas | A |
| 503 sin motivo | Esperar a Notificaciones o a Hacienda dentro de la petición | Avisos y eventos fuera del camino crítico | B |

## Pesos de la nota (para priorizar)

| Criterio | Peso | Qué lo mueve |
|---|---|---|
| Resiliencia | 35 % | Disponibilidad, p99 y peor caída en la ventana y en la ronda final |
| Hitos y evidencias | 30 % | Los 10 hitos documentados, conformidad con el contrato, calidad del código |
| Defensa | 20 % | Individual |
| Integridad | 15 % | Ningún saldo negativo, suma = depositado, sin dobles movimientos |

**Reglas que no hay que romper:** nada de carga, caos ni pruebas de seguridad contra otros grupos · solo datos sintéticos · secretos fuera de Git · capturas y números reales.
