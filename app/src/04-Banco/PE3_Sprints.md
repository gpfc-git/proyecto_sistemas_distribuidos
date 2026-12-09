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
| **A · Cuentas y transferencias** | _nombre_ | Esquema, cuentas, depósitos, transferencias, concurrencia, auditoría, analítica | CI, SQLite bajo 2 réplicas, límite 429 y carga, caos en CI | S3/S4, S5/S6, S10, S12, R5 |
| **B · Pagos, eventos e infraestructura** | _nombre_ | Cargos, abonos, idempotencia, outbox a Hacienda, avisos a Notificaciones | Despliegue, Compose y réplicas, copias de seguridad, métricas y panel | S2/S7, S8, S9, S11, R4 |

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

## Dependencias entre A y B

Qué espera a qué, dónde podéis pisaros y qué puede hacer cada uno sin esperar al otro.

### Lo que bloquea al compañero

| # | Lo hace | Lo espera | Qué | Sprint | Cómo desbloquearlo |
|---|---|---|---|---|---|
| 1 | A | B | `ESQUEMA`: tablas `cuentas` y `movimientos` | 0 | Diseñarlo juntos el miércoles 9 a primera hora y subirlo en un commit pequeño antes de nada más |
| 2 | B | A | Función común que registra un movimiento y publica `movimiento.registrado` en el outbox | 0–1 | Acordar la firma el miércoles, p. ej. `registrar_movimiento(c, tipo, origen, destino, importe_cent, pago=None)`. A la llama desde el principio; B la completa por dentro |
| 3 | A | B | Formato de `destinatario` y canal de Notificaciones (P02) | 0 | A lo apunta en `ACUERDOS.md` en cuanto lo tenga |
| 4 | B | A | Regla de cargos y abonos acordada con Pagos (P03): emparejar por `pago`, compensación | 0 | B lo apunta en `ACUERDOS.md`; A lo necesita para que la auditoría cuadre |
| 5 | A | B | `sub` de la cuenta de servicio de Pagos (acuerdo con P01) | 0 | Antes de que B active `/cargos` y `/abonos` |
| 6 | A | B | Patrón `UPDATE … WHERE saldo_cent >= ?` dentro de `BEGIN IMMEDIATE` | 1 | A lo escribe primero en transferencias; B lo copia en cargos |
| 7 | B | A | Máquina desplegada con 2 réplicas | 1 | A la necesita para comprobar WAL y `busy_timeout` con réplicas reales |
| 8 | B | A | Outbox funcionando | 1–3 | La alerta de R4 y la prueba de caída de Hacienda dependen de él |
| 9 | A + B | A | Libro de movimientos con datos de los dos | 3 | La analítica (S12) necesita depósitos, transferencias, cargos y abonos |
| 10 | A | B | Cuentas, depósitos y transferencias funcionando | 4 | Los necesita el QR de la diapositiva 13 |
| 11 | A + B | B | Los 10 hitos completos en `EVIDENCIAS.md` | 4 | Hasta entonces no se pone la etiqueta `pe3-final` |
| 12 | A + B | A | Las 20 diapositivas | 4 | Hasta entonces no se sube el PDF a Blackboard |

### Dónde podéis pisaros

| Dónde | Por qué | Regla |
|---|---|---|
| `ESQUEMA` | Los dos lo usáis | Ninguna columna nueva sin avisar al otro |
| `dominio.py` | Un solo fichero editado por los dos a la vez | Partirlo: `cuentas.py` (A), `pagos.py` y `salida.py` (B), y que `dominio.py` solo junte los routers |
| `auditoria()` | La escribe A, pero cuenta cargos y abonos de B | B avisa a A si añade un tipo de movimiento |
| Pruebas | Mismo prefijo de fichero | Un fichero por persona: `test_e04_cuentas.py` (A), `test_e04_pagos.py` y `test_e04_eventos.py` (B) |
| `EVIDENCIAS.md` | Los dos rellenáis filas | Cada uno solo sus 5 hitos |
| Despliegue | B despliega lo que A ha subido | A avisa antes de un merge el jueves 10 y durante la ventana (14–17) |
| Ficheros comunes del repo (`requirements.txt`, `app/comun/`, compose, `.github/`) | Compartidos con los otros equipos | Pedir el cambio pronto y en un commit aparte |

### Lo que cada uno puede hacer sin esperar

| A | B |
|---|---|
| Cuentas, consulta por IBAN, depósitos y transferencias (con 1 y 2 acordados) | Despliegue en la máquina, `ciudad.json`, réplicas y salud: no necesita el dominio |
| Concurrencia con `BEGIN IMMEDIATE` y su prueba | Cargos y abonos (con 1 hecho) |
| Auditoría | Idempotencia y sus pruebas (`ejecutar_idempotente` ya viene en la plantilla) |
| CI y la insignia | Copias de seguridad (S9) |
| Límite 429 y carga en local | Métricas, panel y alerta (R4) |
| Caos en CI (R5) | Avisos a Notificaciones |

### Orden para el miércoles 9

1. **Juntos (30 min):** `ESQUEMA` y firma de `registrar_movimiento`. Commit pequeño y merge.
2. **Por separado:** A con cuentas, depósitos y transferencias; B despliega la plantilla en la máquina y después hace cargos y abonos.
3. **Jueves 10:** merge de las dos ramas, despliegue completo y prueba manual con Pagos.

---

## Sprint 0 · Arranque (mar 8 – mié 9)

**Objetivo:** plantilla funcionando, modelo de datos decidido y datos de prueba acordados.

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [✔] | `.env` con `SERVICIO=banco` y `PAREJA=P04`; arrancar con la identidad falsa y pasar las 8 pruebas, cada uno en su portátil | 8 dic | `docker compose --profile dev up -d --build` · `pytest` |

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [✔  ] | Repo de GitHub privado con el profesor invitado | 8 dic | Revisad que `gpfc-git/proyecto_sistemas_distribuidos` sea privado |
| [✔  ] | Diseñar el `ESQUEMA`: `cuentas` (iban, titular, saldo_cent) y `movimientos` como libro (id, tipo, iban_origen, iban_destino, importe_cent, pago, fecha) | 9 dic | Con un libro de movimientos, la auditoría y la analítica salen solas. Repasadlo juntos: B también lo usa |
| [✔  ] | Formato del IBAN: único y sintético (p. ej. `ES00BANC` + contador o uuid) | 9 dic | Nada de IBAN reales |
| [ ] | **Con P01 Identidad:** formato del `sub` de los ciudadanos (será el `titular`) y nombre de las cuentas de servicio (pagos, hacienda…) | 9 dic | |
| [ ] | **Con P02 Notificaciones:** formato de `destinatario` y canal en `POST /v1/notificaciones` | 9 dic | Pasádselo a B, que hace los avisos |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Comprobar que la clave SSH (.pub) y las reglas firmadas llegaron al profesor | 8 dic | El plazo era el lunes 7: si no, mandadlo hoy |
| [ ] | **Con P03 Pagos:** cómo usan `pago`, qué Idempotency-Key mandan en cargo y abono y cómo compensan un cargo si falla el abono | 9 dic | Es lo que más afecta a que el dinero cuadre |
| [ ] | **Con P05 Hacienda:** qué campos espera en `datos` de `movimiento.registrado` (titular/contribuyente, tipo, importe, iban, fecha) | 9 dic | Su invariante: sus movimientos = vuestros eventos |
| [ ] | Rellenar `DEPENDENCIAS = ["hacienda", "identidad", "notificaciones"]`, `/info` y la cabecera de `EVIDENCIAS.md` | 9 dic | |
| [ ] | Crear `ACUERDOS.md` en el repo con todo lo pactado con los cuatro grupos | 9 dic | Sirve de evidencia en la defensa |

**Hecho cuando:** las 8 pruebas pasan a los dos, el esquema está escrito y los acuerdos apuntados.

---

## Sprint 1 · Dominio y despliegue (mié 9 – jue 10)

**Objetivo:** el banco completo, con invariantes protegidos, y desplegado antes del ensayo del viernes.

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [✔ ] | `POST /v1/cuentas` (rol servicio): `{titular}` → cuenta con saldo 0 → 201 `{iban}` | 9 dic | S3/S4 · con Idempotency-Key: misma clave no abre dos cuentas |
| [✔ ] | `GET /v1/cuentas/{iban}`: saldo y últimos movimientos; solo el titular o el inspector (otro → 403, no existe → 404) | 9 dic | Sin estado en memoria: todo de la BD |
| [✔ ] | `POST /v1/depositos` (servicio o inspector): suma al saldo y a `total_depositado` | 9 dic | Única forma de crear dinero |
| [ ] | `POST /v1/transferencias` (titular): origen del titular (si no, 403); origen = destino → 400; sin saldo → 409 | 10 dic | Débito y crédito en **una sola transacción** |
| [ ] | Concurrencia: `BEGIN IMMEDIATE` y comprobar el saldo dentro de la transacción (`UPDATE … WHERE saldo_cent >= ?`), con prueba | 10 dic | S5/S6 · 50 transferencias simultáneas desde una cuenta con saldo para 10 → solo 10 pasan |
| [ ] | `GET /v1/auditoria` (inspector): `suma_saldos_cent`, `total_depositado_cent`, `cuentas`, `transferencias` (+ `cargos`, `abonos`, `saldos_negativos`) | 10 dic | Integridad = 15 % |
| [ ] | `PRAGMA journal_mode=WAL` y `busy_timeout` para que las 2 réplicas no den «database is locked» | 10 dic | Si no, errores 500 bajo carga |
| [ ] | CI en verde en GitHub Actions en cada push y la insignia en el README | 10 dic | R5 (parte) |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [ ] | `POST /v1/cargos` (rol pagos): sin saldo → 409 | 9 dic | Usa el mismo patrón de `UPDATE … WHERE saldo_cent >= ?` que A |
| [ ] | `POST /v1/abonos` (rol pagos) | 10 dic | Según lo acordado con P03: si un abono puede ir sin cargo previo, crea dinero y rompe «suma = depositado» |
| [ ] | Idempotency-Key en todos los POST (`ejecutar_idempotente`); misma clave con otro cuerpo → 409, con prueba | 10 dic | S2/S7 · repetir un cargo o una transferencia mueve el dinero una vez |
| [ ] | Publicar `movimiento.registrado` a Hacienda con el outbox, **en la misma transacción** que cada movimiento (también los de A) | 10 dic | S8 · si Hacienda cae, el evento espera y la transferencia sigue |
| [ ] | Avisar al titular por Notificaciones con `cliente.py` (plazo 2 s, reintentos, cortacircuitos) **fuera** de la transacción del dinero, o por el outbox | 10 dic | Si Notificaciones cae, el dinero se mueve igual: nunca 503 por un aviso |
| [ ] | Entrar por SSH a la máquina, clonar, `.env` fuera de Git, `docker compose up -d --build` | 10 dic | Máquinas disponibles desde el miércoles 9 |
| [ ] | URLs reales de `ciudad.json` y prueba de un evento real a Hacienda y un aviso real a Notificaciones | 10 dic | Solo llamadas según el contrato: nada de carga ni caos contra otros grupos |
| [ ] | 2 réplicas tras nginx sobre el mismo SQLite (volumen), healthchecks y reinicio automático | 10 dic | S11 · `docker compose ps`: todo sano |

**Hecho cuando:** el banco responde en vuestra máquina, `/v1/auditoria` cuadra tras una prueba manual con Pagos y el CI está en verde.

---

## Sprint 2 · Ensayo (vie 11)

**Objetivo:** aprender qué se rompe (no cuenta para la nota).

| ✔ | Tarea | Quién | Notas |
|---|---|---|---|
| [ ] | Asistir al ensayo, mirar el panel y hacer capturas | A + B | Material para las diapositivas 16 y 17 |
| [ ] | Al acabar, pedir `/v1/auditoria`: ¿suma de saldos = total depositado?, ¿algún saldo negativo? | A | Si no cuadra, buscar el movimiento en el libro |
| [ ] | Revisar p99, errores y 429 en el panel durante la carga | A | |
| [ ] | ¿Llegaron a Hacienda todos los eventos? Comparar con sus `movimientos_recibidos` y mirar el outbox | B | |
| [ ] | ¿Cuadran nuestros cargos y abonos con los pagos de P03? | B | |
| [ ] | Leer el informe de la sonda y apuntar los fallos en `EVIDENCIAS.md` | A + B | Tabla «Ensayo del 11 de diciembre» |
| [ ] | Repartir los fallos: cada uno arregla los que caen en su parte | A + B | |

---

## Sprint 3 · Arreglos e hitos restantes (sáb 12 – dom 13)

**Objetivo:** arreglar lo del ensayo y cerrar los 10 hitos.

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [ ] | Arreglar los fallos de su parte, con un commit por arreglo | 13 dic | |
| [ ] | Analítica por lotes sobre el libro de movimientos: volumen por hora, top cuentas, importe medio, comprobación de cuadre | 13 dic | S12 · un endpoint (p. ej. `GET /v1/analitica`, ruta nueva permitida) |
| [ ] | Límite 429 con Retry-After y prueba de carga **en local** para encontrar el techo | 13 dic | S10 · contra la ciudad solo prueba el profesor |
| [ ] | Una prueba de caos propia en el CI (p. ej. matar una réplica a mitad de transferencias y comprobar que la auditoría cuadra) | 13 dic | R5 |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Hito / notas |
|---|---|---|---|
| [ ] | Arreglar los fallos de su parte, con un commit por arreglo | 13 dic | |
| [ ] | Copia de seguridad periódica del SQLite y decisión CAP justificada (un banco elige consistencia: mejor 503 que un saldo mal) | 13 dic | S9 · probar qué pasa si se pierde la base de datos y cómo se restaura |
| [ ] | Prueba de caída de Hacienda: los eventos se quedan en el outbox y se entregan al volver | 13 dic | S8/S10 · evidencia del modo degradado |
| [ ] | Métricas RED, registros JSON con `X-Request-Id`, panel y una alerta (p. ej. outbox con más de N pendientes, o p99 > 1 s) | 13 dic | R4 · es el panel del caos en directo |

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Etiquetas Git por hito (cada uno las de sus hitos) y push | 13 dic | Como en el repo de ejemplo de la plantilla |

**Hecho cuando:** los 10 hitos tienen commit o etiqueta y prueba.

---

## Sprint 4 · Ventana sin aviso y defensa (lun 14 – jue 17)

**Objetivo:** el banco aguanta la ventana de ataque, el dinero cuadra y la entrega queda lista.

### Los dos

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Vigilar el panel durante la ventana por turnos, capturar el ataque y desplegar sin cortes | 14–17 dic | Una hora, de lunes a jueves, entre 9:00 y 21:00 |
| [ ] | `EVIDENCIAS.md`: cada uno sus 5 hitos con commit, prueba y captura | 16 dic | Hitos y evidencias = 30 % |
| [ ] | Diapositivas 20 × 20: cada uno sus 10 (ver reparto abajo) | 16 dic | |
| [ ] | Ensayar la defensa cronometrada (6 min 40 s) y preguntaros el código el uno al otro | 17 dic | Defensa individual: cada uno explica cualquier línea |

### A · Cuentas y transferencias

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Revisar `/v1/auditoria` cada día y después del ataque | 14–17 dic | |
| [ ] | Números reales de la sonda para las diapositivas (disponibilidad, p99, peor caída) | 17 dic | Solo capturas y números reales |
| [ ] | Contrato OpenAPI actualizado con `/v1/analitica` y lo que hayáis añadido | 17 dic | |
| [ ] | PDF de las diapositivas a Blackboard | 17 dic | Límite: vie 18, 9:00 |

### B · Pagos, eventos e infraestructura

| ✔ | Tarea | Fecha | Notas |
|---|---|---|---|
| [ ] | Banco desplegado y estable **antes de las 9:00 del lunes 14** | 14 dic | Desde aquí la sonda cuenta (resiliencia = 35 %) |
| [ ] | Revisar cada día que el outbox está vacío y Hacienda cuadra | 14–17 dic | |
| [ ] | Código QR para la diapositiva 13 (p. ej. una página que abre cuenta, deposita y transfiere con datos sintéticos) | 16 dic | La clase usa el banco en directo |
| [ ] | Etiqueta `pe3-final` y push (mejor el jueves por la noche) | 17 dic | Límite: vie 18, 9:00 |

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

| ✔ | Tarea | Quién | Notas |
|---|---|---|---|
| [ ] | Comprobar antes de las 9:00: etiqueta `pe3-final`, `EVIDENCIAS.md` y PDF en Blackboard | A + B | |
| [ ] | Banco en marcha y panel abierto | A + B | El profesor tira algo en directo |
| [ ] | Defensa: 20 × 20 s y 3 min de preguntas | A + B | |

---

## Riesgos del banco (a vigilar)

| Riesgo | Qué lo rompe | Cómo evitarlo | Quién |
|---|---|---|---|
| Saldo negativo | Dos cargos o transferencias simultáneos que leen el mismo saldo | Comprobar y descontar dentro de `BEGIN IMMEDIATE` | A (y B en cargos) |
| Suma ≠ depositado | Una transferencia a medias por una réplica muerta, o un abono sin cargo | Débito + crédito + evento en la misma transacción; regla de abonos acordada con P03 | A + B |
| Dinero movido dos veces | Pagos reintenta un cargo tras un timeout | Idempotency-Key en todos los POST | B |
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
