# Entrega y defensa del P08

Revisión del 14 de diciembre de 2026 sobre `origin/main` en `ba7ac5b`, con las PR #27, #63, #66, #73 y #79 incorporadas. Las verificaciones nuevas de carga, integración y restauración emplean incidentes sintéticos. Los resultados históricos y las instrucciones completas están en [EVIDENCIAS.md](EVIDENCIAS.md), [DESPLIEGUE.md](DESPLIEGUE.md) y [DEMO_PRO.md](DEMO_PRO.md).

## Matriz de la ficha oficial

| Requisito | Estado | Evidencia y cierre |
|---|---|---|
| Alta de incidentes con gravedad 1–5, rol ciudadano o servicio y respuesta con ID y estado | Verificado en local | `test_e11_incidentes.py` cubre roles, campos, límites, replay, colisión de clave y rollback. El alta válida devuelve `201` según OpenAPI. |
| Consulta del incidente y sus cuatro estados por propietario o inspector | Verificado en local | `test_consulta_por_propietario_o_inspector` y `test_auditoria_clasifica_los_cuatro_estados`. La asignación demostrada utiliza confirmación sintética. |
| Panel de inspector con abiertos por gravedad y media de asignación | Verificado en local | `test_e11_panel_miguel.py` y `test_ciclo_real_panel_outbox_y_auditoria`. |
| Prioridad por gravedad y orden de llegada entre iguales | Verificado en local | Con 500 leves, el crítico se reservó primero y el leve más antiguo, segundo. `test_critico_pasa_delante_de_500_leves` verifica el orden de los leves. |
| Todo crítico asignado o escalado en menos de 5 s | Parcial | El crítico se asignó en 0,0156 s en la demo con Hospital simulado. Las tres ejecuciones con contención larga sumaron 6 de 48 marcas visibles a partir de 5 s desde el envío HTTP. El profesor debe fijar el inicio del plazo, la acción y el acuse que acreditan el escalado operativo. |
| Conservación de incidentes y auditoría de inspector | Verificado en local | Los siete ensayos de carga conservaron el invariante con 128 incidentes únicos por ejecución. Se recuperó una reserva en el segundo intento después de reiniciar un proceso. La restauración comprobó conservación de estados, cola, idempotencia y outbox hasta el punto de copia. |
| Caída de Hospital, persistencia en `recibido` y reintentos | Verificado en local, código abierto | La demo conserva ID y estado, reintenta y registra marca local. La ficha pide `202` en degradado y el OpenAPI publica `201`. El profesor debe fijar el código y a qué altas se aplica. |
| P06 Hospital para consultar camas y asignar | Parcial | El adaptador consulta el mapa por planta y se probó con respuesta lenta y caída simuladas. El ingreso real requiere un actor autorizado, el ID de paciente y una referencia de admisión acordada con P06. |
| P02 Notificaciones, prioridad alta y evento `incidente.asignado` | Parcial | El contrato está acordado. La prueba simula pérdida de acuse y reenvío del mismo evento. Con P02 caído quedaron 112 asignaciones simuladas y 112 avisos pendientes. Falta acreditar que el buzón real recibe un único efecto por ID, por un canal protegido y autorizado. |
| P01 Identidad, tokens RS256 y tolerancia a caída o rotación | Parcial | Las pruebas de P08 validan firma, roles, expiración, renovación y JWKS con claves solapadas o conocidas durante una caída. Falta validar la cuenta de servicio y la emisión de una credencial privada autorizada. |
| Contrato común y ausencia de eventos de entrada de negocio | Parcial | Compose verificó salud, información y métricas. El dominio carece de consumidores de negocio y el endpoint compartido registra y deduplica recepciones. La validación común admite eventos entrantes sin `fecha`, campo obligatorio del contrato. La corrección corresponde a los responsables de la plantilla. P08 incluye `fecha` en su evento saliente. |
| Sonda cada 2 s y evidencia de despliegue en la máquina asignada | Parcial | Se comprobó `/salud/listo` en ambas réplicas y por nginx en el ensayo Docker. La IP quedó en el inventario con la PR #66. La cadencia de la sonda de la ciudad y el SHA efectivo de Azure requieren evidencia del entorno autorizado. El registro del equipo acredita ensayos locales el día 11. |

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

El peor caso de la tercera ejecución acumuló 3,3688 s hasta observar el alta y 2,0593 s adicionales hasta observar la marca. El bloqueo impide que `BEGIN IMMEDIATE` del alta adquiera el único escritor de SQLite. Tras liberarse el escritor todavía compiten las altas y el trabajo de cola. El ensayo con bloqueo corto redujo el máximo del mismo escenario a 3,2064 s. Mantener cortas las escrituras y copiar con la API de SQLite son medidas bajo control del equipo. Reducir el timeout del alta desplazaría parte de la espera a respuestas reintentables. Adelantar la vigilancia cambiaría el criterio de escalado. El camino de solo lectura para una clave idempotente repetida podría quitar escrituras en esa carga, pero las altas nuevas que excedieron el plazo seguirían esperando al escritor. El comportamiento de la aplicación se conserva.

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
- Dos emisores pueden enviar un mismo ID antes de registrar el acuse. La garantía depende de la deduplicación del receptor incluso tras restaurar. Una admisión externa confirmada antes de un fallo local exigirá idempotencia de P06 con clave estable por incidente y cuerpo.
- El ensayo de restauración recuperó tres incidentes, tres entradas de cola, tres claves de idempotencia y un aviso. El P08 arrancó con auditoría `3 = 1 + 2 + 0`, reprodujo el alta con HTTP `201`, recuperó una reserva en el intento 2 y confirmó el aviso simulado con su ID original. La copia incluyó commits del WAL, excluyó una escritura sin commit y dejó fuera el alta posterior al punto de copia. Repetir la restauración hacia el mismo destino conservó la copia existente. El tiempo de recuperación de Azure queda por medir.

## Pendientes por responsable

- **Equipo 12.** Acordar con Jorge el SHA candidato y la ventana de despliegue. Con el acceso autenticado, ejecutar el diagnóstico de solo lectura y registrar SHA, salud individual, procesos, métricas y logs resumidos. En el ensayo autorizado, recoger capturas del panel, línea temporal, resultados de sonda y evidencia de reversión. Medir tiempos de restauración en un volumen independiente.
- **P01, P02 y P06.** Validar la credencial privada de servicio, coordinar el ensayo protegido de entrega y deduplicación de P02, y acordar e implementar con P06 el flujo de admisión autorizado y su referencia idempotente.
- **Profesor y responsables de la plantilla.** Confirmar el alcance de `202` y la acción, el acuse y el origen temporal del plazo crítico. Coordinar la sonda y ventana del ensayo de ciudad. Trasladar a la plantilla la obligación de `fecha` en la recepción común.
