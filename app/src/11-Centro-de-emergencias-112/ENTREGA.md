# Entrega y defensa del P08

**Producción verificada el 16/12** · `7fce239` · Dos API healthy, nginx 1.27.5, worker y vigilante. [Cierre de Azure](EVIDENCIAS.md#cierre-del-despliegue-en-azure) · [Matriz oficial y pendientes](MATRIZ.md) · [Defensa](DEFENSA.md) · [Estudio y aportaciones](ESTUDIO.md)

Matriz histórica del 14 de diciembre de 2026 sobre `ba7ac5b`, con actualización de la candidata del 15 de diciembre desde `87067eb` tras la PR #91. Las verificaciones nuevas de carga, integración y restauración emplean incidentes sintéticos. El [diagnóstico de Azure](EVIDENCIAS.md#azure--14-de-diciembre-de-2026) recoge las comprobaciones de solo lectura del despliegue y la disponibilidad. La [actualización de entrega](EVIDENCIAS.md#confirmación-posterior-de-jorge-y-verificación-de-la-entrega) registra la confirmación posterior de Jorge y las comprobaciones de la revisión. Los resultados históricos y las instrucciones completas están en [EVIDENCIAS.md](EVIDENCIAS.md), [DESPLIEGUE.md](DESPLIEGUE.md) y [DEMO_PRO.md](DEMO_PRO.md).

## Matriz de la ficha oficial

| Requisito | Estado | Evidencia y cierre |
|---|---|---|
| Alta de incidentes con gravedad 1–5, rol ciudadano o servicio y respuesta con ID y estado | Verificado en local | `test_e11_incidentes.py` cubre roles, campos, límites, replay, colisión de clave y rollback. El alta válida devuelve `201` según OpenAPI. |
| Consulta del incidente y sus cuatro estados por propietario o inspector | Verificado en local | `test_consulta_por_propietario_o_inspector` y `test_auditoria_clasifica_los_cuatro_estados`. La asignación demostrada utiliza confirmación sintética. En Azure, la consulta anónima devolvió `401`. Queda comprobar la consulta autenticada. |
| Panel de inspector con abiertos por gravedad y media de asignación | Verificado en local | `test_e11_panel_miguel.py` y `test_ciclo_real_panel_outbox_y_auditoria`. En Azure, el panel devolvió `401` sin token. Queda comprobar la respuesta con rol inspector. |
| Prioridad por gravedad y orden de llegada entre iguales | Verificado en local | Con 500 leves, el crítico se reservó primero y el leve más antiguo, segundo. `test_critico_pasa_delante_de_500_leves` verifica el orden de los leves. |
| Todo crítico asignado o escalado en menos de 5 s | Parcial | El crítico se asignó en 0,0156 s en la demo con Hospital simulado. Las tres ejecuciones con contención larga sumaron 6 de 48 marcas visibles a partir de 5 s desde el envío HTTP. En Azure, el vigilante estaba activo y la cola vacía. El plazo sigue pendiente de prueba funcional. El profesor debe fijar el inicio del plazo, la acción y el acuse que acreditan el escalado operativo. |
| Conservación de incidentes y auditoría de inspector | Verificado en local | Los siete ensayos de carga conservaron el invariante con 128 incidentes únicos por ejecución. Se recuperó una reserva en el segundo intento después de reiniciar un proceso. La restauración comprobó conservación de estados, cola, idempotencia y outbox hasta el punto de copia. En Azure se leyó SQLite en WAL con cero incidentes y la auditoría devolvió `401` sin token. Quedan la auditoría autenticada y el ensayo de restauración en un volumen independiente. |
| Caída de Hospital, persistencia en `recibido` y reintentos | Verificado en local, código HTTP pendiente | La demo conserva ID y estado, reintenta y registra marca local. En Azure se observaron el worker y el vigilante activos, sin trabajo en cola ni actividad de asignación, reintento o escalado. La ficha pide `202` en degradado y el OpenAPI publica `201`. El profesor debe fijar el código y a qué altas se aplica. |
| P06 Hospital para consultar camas y asignar | Parcial | El adaptador consulta el mapa por planta y se probó con respuesta lenta y caída simuladas. Hospital estaba desactivado en Azure. La integración real sigue pendiente. Hospital se encarga de los ingresos. Queda acordar cómo recibe P08 una confirmación de asignación y acreditar recepción única del aviso real. |
| P02 Notificaciones, prioridad alta y evento `incidente.asignado` | Parcial | El contrato está acordado. La prueba simula pérdida de acuse y reenvío del mismo evento. Con P02 caído quedaron 112 asignaciones simuladas y 112 avisos pendientes. Notificaciones estaba desactivado en Azure y el outbox estaba vacío. Jorge confirmó que la prueba de idempotencia está preparada. Queda ejecutarla por un canal protegido y autorizado para acreditar un único efecto por ID en el buzón real. |
| P01 Identidad | Emisión real verificada. Rotación simulada | El 16/12 Azure obtuvo token y JWKS por HTTPS. Se verificaron firma, vigencia y rol. Los cambios de kid y la caída se ensayaron localmente. |
| Contrato común y ausencia de eventos de entrada de negocio | Parcial | En Azure, salud, `/info` y `/metricas` devolvieron `200` por nginx. Se observaron logs JSON de ambas API. El dominio carece de consumidores de negocio y el endpoint compartido registra y deduplica recepciones. La validación común admite eventos entrantes sin `fecha`, campo obligatorio del contrato. La corrección corresponde a los responsables de la plantilla. P08 incluye `fecha` en su evento saliente. |
| Sonda cada 2 s y evidencia de despliegue | Parcial | El registro de Azure y el inventario SSH confirman 7fce239. Falta la serie externa de las rondas. |

[Ficha oficial P08](../../../docs/fichas/P08_emergencias.md) · [OpenAPI](../../../docs/contratos/P08_emergencias.openapi.yaml)

## Investigación del plazo

El caso histórico de 5,0582 s tenía 2,0785 s desde la primera lectura que vio el alta hasta la primera que vio la marca. Por diferencia, 2,9797 s transcurrieron entre el envío del POST y la observación del alta. El medidor registra ahora ese tramo por separado. Un lector independiente sondea cada 10 ms y mide cuándo son visibles los commits.

| Escenario | Bloqueo de escritura (s) | Máximo desde persistencia (s) | Máximo desde HTTP (s) | Críticos a partir de 5 s desde HTTP |
|---|---:|---:|---:|---:|
| Núcleo, retención 0,65 s | 0,6547 | 3,5339 | 4,3146 | 0/16 |
| Hospital lento, retención 0,65 s | 0,6546 | 3,5098 | 4,3266 | 0/16 |
| Hospital caído, retención 2,45 s, ejecución 1 | 2,4546 | 2,0994 | 5,3969 | 3/16 |
| Hospital caído, retención 2,45 s, ejecución 2 | 2,4533 | 2,0567 | 5,1255 | 1/16 |
| Hospital caído, retención 2,45 s, ejecución 3 | 2,4520 | 2,0705 | 5,4281 | 2/16 |
| Hospital caído, retención 0,65 s | 0,6514 | 2,0537 | 3,2064 | 0/16 |
| Notificaciones caídas, retención 0,65 s | 0,6544 | 2,0565 | 3,2478 | 0/16 |

El peor caso de la tercera ejecución acumuló 3,3688 s hasta observar el alta y 2,0593 s adicionales hasta observar la marca. El bloqueo impide que `BEGIN IMMEDIATE` del alta adquiera el único escritor de SQLite. Tras liberarse el escritor todavía compiten las altas y el trabajo de cola. El ensayo con bloqueo corto redujo el máximo del mismo escenario a 3,2064 s. Mantener cortas las escrituras y copiar con la API de SQLite son medidas bajo control del equipo. Reducir el timeout del alta desplazaría parte de la espera a respuestas reintentables. Adelantar la vigilancia cambiaría el criterio de escalado. La candidata usa un camino de lectura para las claves confirmadas. Las altas nuevas siguen esperando al escritor. Las mediciones comparadas se registran en EVIDENCIAS.md.

```bash
p=app/src/11-Centro-de-emergencias-112/pruebas
python3 -B "$p/medir_escalado.py" --retencion 0.65
python3 -B "$p/medir_escalado.py" --escenario hospital-lento --retencion 0.65
for intento in 1 2 3; do
  python3 -B "$p/medir_escalado.py" --escenario hospital-caido --retencion 2.45
done
python3 -B "$p/medir_escalado.py" --escenario hospital-caido --retencion 0.65
python3 -B "$p/medir_escalado.py" --escenario notificaciones-caidas --retencion 0.65
```

[Concurrencia en WAL](https://www.sqlite.org/wal.html#concurrency)

## Concurrencia y recuperación

- Alta, entrada en cola y respuesta idempotente se guardan en la misma transacción. Con 129 respuestas `201` por ejecución hubo 128 IDs únicos, 128 filas de cola y 128 claves persistidas. La prueba de rollback comprueba el reintento tras un fallo de escritura.
- La reserva se revalida bajo el bloqueo de escritura. El vencimiento permite recuperarla tras reinicio y su token impide confirmar con una reserva obsoleta. La confirmación y el outbox también se revierten juntos cuando falla su escritura.
- Dos emisores pueden enviar un mismo ID antes de registrar el acuse. La garantía depende de la deduplicación del receptor incluso tras restaurar. Hospital tramita el ingreso. P08 conserva el ID de aviso y aún debe acordar el canal de confirmación de asignación.
- El ensayo de restauración recuperó tres incidentes, tres entradas de cola, tres claves de idempotencia y un aviso. El P08 arrancó con auditoría `3 = 1 + 2 + 0`, reprodujo el alta con HTTP `201`, recuperó una reserva en el intento 2 y confirmó el aviso simulado con su ID original. La copia incluyó commits del WAL, excluyó una escritura sin commit y dejó fuera el alta posterior al punto de copia. Repetir la restauración hacia el mismo destino conservó la copia existente. El tiempo de recuperación de Azure queda por medir.

## Pendientes por responsable

- **Miguel.** Coordinar el ensayo autorizado del worker, vigilante y panel con un incidente sintético. Recoger el resultado de la sonda de ciudad, la línea temporal y la evidencia de continuidad y reversión en Azure. Medir la restauración en un volumen independiente.
- **Jorge.** Acordar con Miguel el SHA candidato y la ventana de cualquier despliegue futuro. Validar el invariante de auditoría y el comportamiento del backend en el ensayo funcional.
- **P02 y P06.** Ejecutar con P02 la prueba real de idempotencia ya preparada. Acordar con P06 la confirmación de asignación y probar el aviso real sin duplicados.
- **Responsables de la plantilla.** Exigir `fecha` en la recepción común de eventos.
- **Profesor.** Confirmar el alcance de `202` y la acción, el acuse y el origen temporal del plazo crítico. Coordinar la sonda y la ventana del ensayo de ciudad.

## Arquitectura y límites de la entrega

```mermaid
flowchart LR
    C[Cliente] --> N[Nginx]
    N --> A[API 1]
    N --> B[API 2]
    A --> D[(SQLite WAL)]
    B --> D
    W[Worker] <--> D
    V[Vigilante] <--> D
    W -. consulta de camas .-> H[P06 Hospital]
    A -. aviso de asignación .-> H
    B -. aviso de asignación .-> H
    A -. outbox .-> P[P02 Notificaciones]
    B -. outbox .-> P
    A -. JWKS .-> I[P01 Identidad]
    B -. JWKS .-> I
```

El alta y su resultado idempotente se confirman junto con la entrada en cola. El worker obtiene una reserva con token y vencimiento, sale de la transacción y consulta Hospital. Solo una confirmación de asignación válida cambia el estado y escribe el aviso, en la misma transacción. Dos procesos pueden enviar el mismo aviso antes de registrar un acuse. La deduplicación del efecto corresponde al receptor. El vigilante registra una marca local recuperable mientras la asignación sigue pendiente.

En la candidata local, un replay confirmado consulta WAL sin pedir el escritor. Las claves ausentes pasan por la transacción compartida, que vuelve a comprobar la clave y guarda el efecto y la respuesta juntos. El outbox excluye destinos desactivados o no autorizados antes de aplicar el límite del lote. Un lote grande de avisos de un destino desactivado deja avanzar al destino activo. Los avisos desactivados se conservan, con su mismo ID y sin consumir intentos mientras estén desactivados. Los fallos de envío a destinos activos siguen usando backoff, con reintento tras el siguiente vencimiento.

### Protocolo coordinado pendiente

| Dependencia | Preparación local | Condición para el ensayo real |
| --- | --- | --- |
| P06 Hospital | Respuesta `libres_por_planta`, ausencia de camas, respuestas inválidas, timeout y vuelta de la consulta. Con camas libres el caso sigue `recibido` hasta confirmar la asignación. | Confirmar versión, canal HTTPS, token de servicio y acuse persistente del aviso. Hospital hace el ingreso. Falta el canal de confirmación de asignación. |
| P02 Notificaciones | Sobre con ID, fecha, `origen: emergencias` y datos `incidente_id`, gravedad entera 1–5, `llamante` y prioridad alta. El simulador recibe el mismo ID y cuerpo y deja una sola entrega. | Confirmar canal protegido y aceptación del token de servicio. Acordar `usuario-1` o `usuario-2` con su `sub` exacto. En el ensayo autorizado usar dos POST idénticos y la misma `Idempotency-Key`. Esperar 200 `procesado`, 200 `repetido` y una entrada en el buzón observado por su titular. |
| Profesor y plantilla | HTTP 201 vigente y prueba local de reproducción de un 202 previamente persistido. Plazo observado desde POST y desde persistencia. | Acordar cuándo corresponde 202, dónde empieza el plazo crítico y qué acuse acredita el escalado operativo. Acreditar la sonda de ciudad de 2 s y pedir al equipo común la validación obligatoria de `fecha` en la recepción. |

El catálogo efectivo de Azure publicaba P02 por HTTP. La sonda HTTPS anónima desde Azure agotó el tiempo de conexión. El envío del evento real sigue a la espera de un canal protegido y autorización. Hospital y Notificaciones se mantienen desactivados en producción.

En `7fce239`, `ciudad.json` publica P06 en `http://158.220.83.35` y P02 en `http://16.16.148.126`. Acordar un canal protegido y una ventana con ambos equipos antes de enviar tokens o datos. En P06, `GET /v1/camas` solo acredita disponibilidad. El [acuerdo actualizado](INTERFACES.md#acuerdo-actualizado-con-p06-hospital) deja el ingreso en Hospital y el aviso posterior en P08. Para completar la asignación falta confirmar cómo se correlaciona la actuación de Hospital con el incidente. En P02 queda comprobar con el titular del buzón el efecto único de los dos envíos idénticos y confirmar que su entorno acepta el token de servicio.

### Trazabilidad de los hitos comunes

| Hitos | Evidencia actual | Pendiente |
| --- | --- | --- |
| S2, S5, S6 y S7 | Reintentos, cortacircuitos, prioridad, reserva exclusiva, rollback, replay y dos procesos sobre el mismo SQLite. | Acordar la señal de modo degradado si el profesor exige un código distinto solo en ese caso. |
| S8 y S9 | Outbox transaccional, reenvío con el mismo ID, copia WAL y restauración en una base independiente. SQLite comparte volumen entre procesos del mismo host. Ante un fallo del disco o del host, la recuperación depende de una copia disponible. | Efecto único en el buzón real de P02 y restauración cronometrada fuera del volumen productivo. |
| S10, S11 y R4 | Balanceador y dos API documentados en Azure, salud, métricas RED y logs JSON. Los ensayos locales de alta disponibilidad sobre `7fce239` acreditan la recuperación de réplicas. El ensayo local de la PR #101 verificó [341 rechazos 429 locales y 16/16 sondas HTTP 200](EVIDENCIAS.md#respuesta-429-con-nginx-real). | Acreditar la sonda de 2 s y el canal de alerta en la ciudad. |
| S12 | El panel calcula abiertos por gravedad y media de asignación. | El panel satisface la alternativa de analítica. Adjuntar captura. |
| R5 | Los dos checks de la PR #92 pasaron. En el SHA fusionado se verificaron 163 pruebas E11 y 398 generales, además de la restauración sintética. Jorge comunicó diez ensayos Docker correctos sobre ese SHA. | Evidencias de la ventana de ciudad del 18. |

### Decisiones que afectan a la nota

1. **Respuesta de alta**. El 201 vigente crea un recurso consultable y durable. La ficha pide 202 si Hospital falla. En el diseño asíncrono el resultado puede conocerse después de responder. Proponemos mantener 201 salvo que el profesor defina una señal observable al aceptar, o autorice 202 sistemático por procesamiento pendiente. En ese caso hay que acordar contrato, guardar el código en la misma transacción y reproducir los códigos históricos. Una entrada incorrecta sigue siendo 400. La imposibilidad de persistir nunca se acredita como aceptación.
2. **Escalado**. Medir desde el POST hasta la primera asignación confirmada o el acuse externo acordado. Mantener por separado creado, visibilidad desde otra conexión y marca local. En las dos corridas integradas de candidata con bloqueo prolongado, 4/32 alcanzaron o superaron 5 s y el peor tardó 5,5215 s. La serie histórica de 6/48 corresponde a otros ensayos. La cota universal requiere limitar la espera del escritor o rediseñar la aceptación duradera. El vigilante comparte ese escritor.
3. **429**. La API aplica una cuota por proceso. El proxy distingue salud y aplicación por IP. La PR #101 incorporó en `main` el JSON y `Retry-After: 1` para rechazos locales del proxy y preservó la respuesta de la API. El ensayo con nginx 1.27.5 acreditó cuatro zonas de rechazo. La última revisión verificada en Azure es `7fce239`. La cuota agregada de 20/s por sujeto y la exigencia de fecha en eventos siguen pendientes en el código común.
4. **Operación**. Durante el despliegue del 16 se observaron 16 sondas fallidas consecutivas desde la VM y 10,229 s entre el primer fallo y el siguiente HTTP 200. La duración exacta del corte queda indeterminada por el muestreo. La regla 9 permite actualizar durante la evaluación y exige mantener el servicio desde el 14 a las 09:00 hasta el fin de las defensas. La ventana sin aviso es una hora del 14 al 17 entre las 09:00 y las 21:00. El viernes la ronda es en directo. [Medición del despliegue](EVIDENCIAS.md#disponibilidad-y-muestreo)

### Checklist del viernes 18 antes de las 09:00

- [x] Jorge verificó la fusión de la PR 92 y los dos checks. SHA funcional en Azure `7fce239`. Catálogo del SHA con emergencias en `http://74.148.49.226` y destinos P02 y P06 desactivados en el entorno.
- [x] Registro de copia íntegra, referencias de rollback, volumen conservado, endpoints y P01 real. Ensayos de réplicas y pruebas locales documentados.
- [x] PR #101 fusionada en `043f00c`. La PR #100 documenta el despliegue y reúne los materiales para la defensa.
- [ ] **Miguel** comprueba el diff y la CI de la actualización de la PR #100 y registra su aprobación antes de incorporarla. Verificar repositorio privado y acceso del profesor.
- [ ] **Miguel** confirma VM admitida, visibilidad desde la ciudad y sonda de 2 s. Recuperar los informes del profesor con disponibilidad, p99, peor caída, conformidad, integridad y alerta. Mantener la VM operativa durante todas las defensas.
- [ ] **Ambos** completan las capturas auténticas de los diez hitos, informe del 11, ventana sin aviso y cambios justificados. Comprobar la prueba oficial de contrato. El cierre documental conserva las rutas oficiales.
- [ ] **Miguel** coordina P02 y P06 con los [mensajes preparados](INTERFACES.md#mensajes-para-coordinar-las-pruebas). **Jorge** plantea 201/202, plazo y acuse al profesor. Registrar qué quedó simulado.
- [ ] **Ambos y coordinación del repositorio** resuelven la etiqueta. E §§7 y 10 exigen `pe3-final` antes de las 09:00. CONTRIBUTING §7 exige prefijo para etiquetas de equipo. Una etiqueta Git compartida apunta a un solo commit. Acordar quién creará la única referencia final sobre main con el cierre integrado, verificar SHA y acceso y conservar constancia. No mover una existente.
- [ ] **Jorge y Miguel** ensayan 20 × 20 s con diez intervenciones cada uno y tres minutos de preguntas. Probar QR, reloj automático y acceso al panel desde otra pantalla. Completar 16–19 con los datos disponibles y mantener explícitos los de la ronda futura.
- [ ] **Jorge** exporta el PDF revisado de 20 páginas y lo sube a Blackboard antes de las 09:00. **Miguel** abre la entrega, verifica páginas, legibilidad y justificante. El PPTX con avance automático se utiliza en sala.
- [ ] **Durante la defensa** solo el profesor induce fallos. Ambos explican la observación en vivo, anotan resultados y contrastan los incidentes únicos con auditoría y plazo crítico.

### Autoevaluación orientativa

E §9 pondera resiliencia 35 %, integridad 15 %, hitos 30 % y defensa individual 20 %. Faltan el 50 % medido por el profesor y la exposición. Como escenario de preparación, si se obtuvieran 7 en resiliencia, 6 en integridad, 7 en hitos y 8 en defensa, la suma sería **7,05/10**. Se descuentan en esta hipótesis el plazo crítico, los acuses pendientes y capturas ausentes. Un punto menos de resiliencia resta 0,35. Son supuestos, sin conversión publicada de cada fallo a nota. La práctica pesa un 15 % del curso y exige al menos 5,0.
