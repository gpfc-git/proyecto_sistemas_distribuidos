# Defensa del P08 · Centro de Emergencias 112

Las demostraciones se ejecutan desde la raíz con `.venv`. El script usa SQLite temporal, datos sintéticos, JWT firmados localmente y ASGI en proceso. Hospital es un simulador y el transporte HTTP saliente está bloqueado. Ejecutad las demos en local. El profesor dirige la carga y el caos de ciudad. En la defensa el equipo observa las sondas, el panel y los contadores.

Llevad la [evidencia de los hitos](EVIDENCIAS.md#diez-hitos-del-profesor) a la defensa. Empezad por la prioridad de cola y el modo degradado. Para la parte de persistencia, ejecutad `python3 -B app/src/11-Centro-de-emergencias-112/pruebas/ensayar_restauracion.py`. La salida acredita la integridad de la base restaurada, el replay `201`, la recuperación de una reserva y el reenvío de un aviso con su ID original.

## «Con 500 avisos leves en cola, entra uno grave: enseñad que pasa delante.»

```sh
p=app/src/11-Centro-de-emergencias-112/pruebas/demo_profesor.py
.venv/bin/python -Bu "$p" prioridad
.venv/bin/python -B -m pytest -q tests/test_e11_integracion_miguel.py::test_critico_pasa_delante_de_500_leves
```

Mostrad primero la auditoría con 500 avisos pendientes. El script añade un incidente de gravedad 5 por HTTP. La primera reserva del worker es para ese incidente, aunque todos los leves sean anteriores. La segunda es para el leve más antiguo. La prueba automatizada verifica además el orden completo de los 500 leves.

En la repetición del 14 de diciembre, la confirmación simulada fue visible a **0,0156 s desde el POST** y **0,0103 s desde el timestamp de alta**. Quedaron **501 IDs únicos**, 501 filas en cola y una fila de outbox. La auditoría dio **501 = 1 asignado + 500 pendientes + 0 cerrados**. Una llamada a Hospital ya en curso conserva su reserva. El crítico pasa delante del trabajo pendiente en la siguiente reserva elegible.

## «Si el hospital no responde, ¿qué estado tiene el incidente y cuándo se reintenta?»

```sh
.venv/bin/python -Bu app/src/11-Centro-de-emergencias-112/pruebas/demo_profesor.py hospital
```

El POST devuelve HTTP `201` con `estado: recibido` en la versión vigente. El GET devuelve ese mismo estado y la repetición del POST conserva código, cuerpo e ID. El worker libera la reserva y programa otro intento. El vigilante funciona mientras el worker espera y registra una marca local sin cambiar el estado público. Cuando Hospital responde con camas libres en el cuarto intento, el incidente sigue en `recibido` hasta que exista una admisión autorizada y confirmada. La auditoría final fue **1 = 0 + 1 + 0**, con una fila de incidente, cola e idempotencia, y cero eventos de asignación.

| Intento | Llamada desde el POST | Resultado simulado | Vuelve a ser elegible desde el POST |
| --- | ---: | --- | ---: |
| 1 | 0,036 s | Timeout | 1,037 s |
| 2 | 1,061 s | Timeout | 3,062 s |
| 3 | 3,104 s | Timeout | 7,104 s |
| 4 | 7,194 s | Camas libres, sigue pendiente | 15,195 s |

La marca local se registró a **2,1085 s desde el POST** y a **2,0944 s desde el timestamp de alta**. El simulador produce los timeouts de inmediato. En servicio, el GET emplea un intento HTTP con timeout de 2 s por fase. También pueden intervenir la renovación del token, el circuito y la latencia de Hospital.

El backoff persistido empieza al reprogramar tras un intento sin asignación. Sigue **1, 2, 4, 8, 16, 32, 60 s** y se mantiene en 60 s en los intentos siguientes. El worker no fija un máximo de intentos mientras el estado siga pendiente. Cuando no encuentra trabajo, espera 250 ms antes de volver a sondear. La elegibilidad marca el momento más temprano; otras reservas, carga y contención pueden retrasar la siguiente llamada. Una reserva abandonada vuelve a ser elegible al vencer a los 6 s, siempre que se cumpla su disponibilidad. El vigilante sondea cada 100 ms y puede marcar al crítico pendiente desde 2 s tras el alta si ya fue reprogramado, o desde 3 s en los demás casos.

## «¿Rechazáis alguna emergencia en algún caso? (Nunca debería ser así: 202).»

La caída de Hospital no impide aceptar una emergencia válida cuando Identidad, los límites de entrada y SQLite permiten el alta. El código vigente responde **201** según OpenAPI y el estado inicial es `recibido`. El texto de modo degradado de la ficha y la indicación del profesor piden **202 Accepted**. Hay que confirmar si se modifica el contrato para todas las altas válidas pendientes o solo para el modo degradado.

Proponemos **202 para toda alta pendiente aceptada**. Todas se tramitan de forma asíncrona y el POST no consulta a Hospital. Así se evita depender del circuito de una réplica o añadir una llamada externa al alta. Si se exige 202 solo en modo degradado, hay que acordar la señal que usa cada réplica para tomar esa decisión. La respuesta se devolvería tras confirmar juntos el incidente, su entrada de cola y el código y cuerpo idempotentes. Una repetición recuperaría la respuesta original incluso tras cambiar el estado de Hospital. Las claves ya aceptadas con 201 deberían seguir reproduciendo 201.

| Respuesta vigente | Qué demuestra |
| --- | --- |
| `201` | El alta se confirmó y la cola tiene el incidente. El GET permite seguirlo. |
| `400`, `401`, `403`, `409` | Validación, autenticación, permisos o conflicto de la clave. |
| `413` | El cuerpo supera el límite de 64 KiB de entrada. El alta no se ejecuta. |
| `429` | Se agotó el límite de peticiones. El alta no se ejecuta. Respetad `Retry-After` cuando esté presente y repetid con la misma clave. |
| `503` del P08 | No se pudo aceptar por un fallo de persistencia. Reintentad con la misma clave. Si se pierde la respuesta o vence el timeout del proxy, el resultado puede ser desconocido. La misma clave permite recuperar una respuesta ya confirmada. |

Tras autorizar y aplicar el cambio de contrato, verificad con una **clave nueva** que el POST imprime `202`, que un GET inmediato devuelve el mismo ID en `recibido` mientras persiste el degradado y que al repetir con la misma clave se obtiene el mismo código e ID y `Idempotent-Replayed: true`. Comprobad también las respuestas inválidas anteriores y que la auditoría cuente una sola alta. Mientras tanto, esa secuencia debe mostrar `201` y la evidencia se presenta con el código real.

Un experimento aislado, fuera del endpoint, invocó el helper común con `codigo_ok=202`. Al devolver la respuesta, otra conexión ya veía el incidente en `recibido`, su única fila de cola y el código 202 en idempotencia. La repetición, aun configurada con código inicial 201, reprodujo el 202 original.

## Verificación en el servidor autorizado

Usad las instrucciones de [DESPLIEGUE.md](DESPLIEGUE.md). Ejecutad las consultas desde un host autorizado. `P08_URL` es la URL base confirmada por Miguel, sin barra final. Cargad por vía privada `TOKEN_CIUDADANO` y `TOKEN_INSPECTOR` y desactivad el trazado de la terminal antes de usarlos.

```sh
: "${P08_URL:?Falta la URL base confirmada}"
for ruta in salud/vivo salud/listo info metricas; do
  curl -fsS "$P08_URL/$ruta"
done
curl -fsS -H "Authorization: Bearer $TOKEN_INSPECTOR" "$P08_URL/v1/panel"
curl -fsS -H "Authorization: Bearer $TOKEN_INSPECTOR" "$P08_URL/v1/auditoria"
```

Para el alta sintética individual, solo tras autorizar el ensayo:

```sh
: "${TOKEN_CIUDADANO:?Falta el token ciudadano de prueba}"
clave="p08-demo-$(uuidgen)"
cuerpo='{"ubicacion":"Sector ficticio","descripcion":"Ensayo autorizado","gravedad":5}'
for vuelta in 1 2; do
  curl -sS -i --max-time 12 \
    -H "Authorization: Bearer $TOKEN_CIUDADANO" \
    -H "Idempotency-Key: $clave" -H 'Content-Type: application/json' \
    --data "$cuerpo" "$P08_URL/v1/incidentes"
done
# Asignar a INCIDENTE_ID el id de la respuesta exitosa.
curl -fsS -H "Authorization: Bearer $TOKEN_CIUDADANO" "$P08_URL/v1/incidentes/$INCIDENTE_ID"
```

En el host Docker, con la función `p08` de la guía, buscad el incidente en los registros del worker y el vigilante:

```sh
p08 ps
p08 logs --no-log-prefix --since 5m worker-p08 vigilante-p08 | grep -F "$INCIDENTE_ID"
curl -fsS -H "Authorization: Bearer $TOKEN_INSPECTOR" "$P08_URL/v1/auditoria"
```

El log del worker identifica intento y resultado. El vigilante registra `critico_escalado`. Las métricas globales no acreditan el plazo de un incidente. Para medirlo, correlacionad su POST con la transacción de asignación o la marca observada desde otra conexión y verificad `recibidos = asignados + pendientes + cerrados`.

## Límites y decisiones abiertas

En el ensayo de Fase 5 con Hospital caído y bloqueo largo, **16/16** críticos quedaron bajo cinco segundos desde persistencia y **15/16** desde HTTP. Máximos de **2,0560 s** y **5,1032 s**, respectivamente. El crítico fuera de plazo tardó **2,0140 s** de persistencia a marca visible y **3,0892 s** de HTTP a alta visible. El mismo SQLite impide escribir el alta o el escalado mientras otro escritor retiene el bloqueo. En la candidata, los replays confirmados consultan SQLite en lectura. Un alta nueva sigue esperando al escritor. Acortar el timeout del alta convertiría parte de la espera en errores reintentables. Conservamos la política de Fase 5 y el límite medido. La marca local requiere que el profesor confirme qué acción y acuse cuentan como escalado operativo. [EVIDENCIAS.md](EVIDENCIAS.md)

`origin/main` en `ba7ac5b` incluye la IP registrada por Jorge y el transporte de la PR #79. Para las rutas autenticadas de la demo, usad HTTPS verificado o un canal protegido autorizado hasta el puerto local de P08. En las tres repeticiones nuevas con Hospital caído y bloqueo largo, 6 de 48 críticos alcanzaron cinco segundos desde HTTP. Desde persistencia los 48 quedaron bajo el umbral. Mostrad ambos intervalos y el peor caso de **5,4281 s** antes de plantear al profesor qué inicio y qué acuse cuentan. [Mediciones de entrega](EVIDENCIAS.md#mediciones-de-entrega-bajo-contención-sqlite)

## Continuidad, reinicio y restauración locales

Desde la raíz, activad el entorno Python que tiene instaladas las dependencias.

```bash
p=app/src/11-Centro-de-emergencias-112/pruebas
python3 -Bu "$p/demo_profesor.py" prioridad
python3 -Bu "$p/demo_profesor.py" hospital
python3 -B "$p/medir_replay.py" --retencion 2.45
python3 -B "$p/ensayar_restauracion.py"
python3 -B "$p/medir_escalado.py" --escenario notificaciones-caidas --retencion 0.65
```

Mostrad el replay 201 con el mismo ID bajo un escritor activo, el reintento del crítico degradado y la auditoría. El ensayo de restauración debe mostrar integridad OK, replay 201, reserva recuperada en el intento 2 y el mismo ID en el outbox. El medidor levanta procesos aislados, reemplaza uno y comprueba la recuperación de su reserva, con una base temporal. La pérdida de acuse y la deduplicación simulada tienen una prueba puntual.

```bash
python3 -B -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning \
  tests/test_e11_integraciones_miguel.py::test_outbox_recupera_identificador_y_destino_descarta_repetidos
```

Para demostrar la caída de una réplica real en Docker local, usad el siguiente ensayo. En Linux el contexto habitual es `default`. Con Docker Desktop seleccionad `desktop-linux` cuando sea vuestro contexto local.

```bash
P08_DOCKER_CONTEXT=desktop-linux bash "$p/ensayar_replicas.sh" --solo-config
P08_DOCKER_CONTEXT=desktop-linux bash "$p/ensayar_replicas.sh"
```

El ensayo valida una red interna, ausencia de puertos publicados y un volumen propio. Construye la imagen desde el árbol local, arranca cinco contenedores y escribe un único incidente sintético por el repositorio local. Comprueba los cuatro endpoints por nginx con ambas réplicas y otra vez con una detenida. Reinicia los procesos sobre el mismo volumen, comprueba el incidente en cada API y detiene el proyecto conservando el volumen. Si Docker no está disponible, usad la demo de procesos del medidor y declarad pendiente la ejecución del escenario Docker.

Si aparece un error HTTP, guardad la salida completa. El ensayo registra la fase y cada `GET`, muestra las IP de las réplicas y, ante un fallo, comprueba DNS y la conectividad directa desde nginx. Los logs se recogen antes de detener el proyecto. El proceso termina con error si una sonda falla.

Después del ajuste del arranque en frío, ejecutad tres ensayos consecutivos en Docker Desktop. Cada uno crea un proyecto y volumen nuevos. El guion comprueba los logs de arranque de dos workers por API y exige sondas HTTP directas antes de parar una réplica. Conserva el fallo si detecta un worker caído, reiniciado o pendiente de arrancar. Se mantienen los sondeos por nginx y las comprobaciones de integridad y persistencia.

```bash
P08_DOCKER_CONTEXT=desktop-linux bash "$p/ensayar_replicas.sh" --repeticiones 3
```


### Validación de alta disponibilidad de nginx

```bash
P08_DOCKER_CONTEXT=desktop-linux bash "$p/ensayar_replicas.sh" --validar-ha
```

El control recupera la configuración DNS dinámica anterior con trazas de upstream, y la compara con diez proyectos nuevos de la candidata. Cada proyecto crea su propia SQLite y conserva su volumen. Se registra `nginx -T`, se arrancan los cuatro workers y se comprueba cada API directamente. Se detiene por separado cada réplica y se prueba su recuperación. En la candidata también se comprueba el relanzamiento automático de cada API y la persistencia tras reiniciar el conjunto. Del reinicio conjunto se verifica la recuperación posterior. Para rotar IP, se arrancan los reemplazos con las IP anteriores ocupadas, se verifica que tienen direcciones distintas y se retiran los originales con los reemplazos saludables.

El resultado registra 200, 502, 504, otros errores, latencias, intentos upstream y confirmación de recuperación. Un fallo observado durante la caída de una API o la sustitución hace fallar el ensayo aunque se recupere posteriormente. Se exige el mismo incidente tras el replay en cada réplica, una sola fila idempotente, integridad SQLite y un nginx que conserve su instante de arranque. El guion guarda `nginx-efectivo.conf`, `nginx.log`, `sondas-ha.jsonl` y `resultado-ha.json` en la carpeta temporal de cada proyecto.
