# Panel del Banco P04

[Abrir el panel público](https://banco-evo.tailc3d68f.ts.net/panel/) · [QR de la clase](../evidencias/QR-panel.svg) · [Prueba de relevo](../EVIDENCIAS.md#c5--copia-de-seguridad)

El panel es público, de solo lectura y sin inicio de sesión. Se aloja en el equipo de respaldo y conserva la misma URL cuando cambia el servidor activo. Las horas se muestran en horario de Madrid.

## Qué muestra cada pestaña

[**Resumen**](https://banco-evo.tailc3d68f.ts.net/panel/) abre con la disponibilidad, las métricas y el cuadre del banco de prácticas. La latencia de `/salud/listo` se mide desde la pasarela y excluye la conexión del navegador. Un circuito cerrado permite llamadas, sin comprobar de nuevo que la dependencia responda.

El libro indica el servidor y la hora de consulta. La suma de saldos incluye la cuenta puente. **Ver historial** permite filtrar hasta los 100 movimientos más recientes por tipo. Si falla la lectura, cambia el servidor durante la comprobación o el dato supera diez segundos, el panel retira los importes y cierra el historial. «Libro sin conexión» no significa que el saldo sea cero.

[**Relevos**](https://banco-evo.tailc3d68f.ts.net/panel/#relevos) compara la ruta y el código HTTP en dos filas. El panel conserva hasta 450 muestras, unos 15 minutos. Marca un relevo cuando observa la primera respuesta correcta del otro servidor. Esa hora puede ser posterior al arranque de las réplicas.

**Pausar** conserva la lectura del libro con su hora en ese navegador. Las sondas continúan. **Actualizar** pide el último resultado sin salir de la pausa. **Reanudar** recupera la actualización automática.

## De dónde salen las peticiones

**Peticiones HTTP** es el contador del proceso que respondió a `/metricas` desde su arranque. Incluye las sondas que recibió. La cifra puede bajar si responde otro proceso.

Cada dos segundos el panel consulta `/salud/vivo`, `/salud/listo`, `/info` y `/metricas` en la pasarela. Cada navegador lee `/panel/api/status`. Abrir el panel en más pantallas no multiplica esos cuatro GET.

**Desglose** cuenta los accesos a nginx del servidor activo en los últimos 60 segundos completos. La tasa es el total dividido entre 60. Cada acceso entra en una sola categoría.

| Categoría | Qué cuenta |
|---|---|
| Consultas del panel con marca | GET a esas cuatro rutas con `User-Agent: P04-observador/1.0` |
| Otras comprobaciones de salud | Resto de accesos a `/salud/*` |
| Otras consultas de información | Resto de accesos a `/info` o `/metricas` |
| Lecturas | GET a `/v1/*` |
| Intentos de escritura | POST a `/v1/*`, incluidos fallos y reintentos |
| Otras peticiones | El resto de los accesos |

Los códigos 429 y 5xx ya cuentan en esas filas. Un POST no acredita una operación confirmada. La marca identifica las sondas etiquetadas, sin atribuir el resto del tráfico a personas concretas.

El panel oculta el desglose si falta cobertura del minuto, el servidor no coincide, los recuentos no cuadran o el intervalo terminó hace más de doce segundos.

Docker también consulta `/salud/listo` directamente en cada réplica cada cinco segundos. Estas llamadas llegan a los contadores de los procesos sin pasar por nginx. Los dos recuentos cubren intervalos y puntos de medida diferentes.

El 18/12, de 00:31:21 a 00:32:21 en Madrid, nginx registró 129 peticiones. El panel hizo 120 (30 rondas de cuatro) y las otras nueve comprobaron la salud. No hubo lecturas ni escrituras en `/v1/` en ese minuto.

## Datos y comprobaciones

En EVO, `origen.py` lee el libro activo. El resumen llega por SSH a `recibir-resumen.sh`. Cuando el respaldo toma el relevo, `private_reader.py` lee el libro local. `host.py` solo publica los campos permitidos. De cada movimiento muestra fecha, tipo e importe. No publica titulares, números de cuenta, identificadores de operación, credenciales ni líneas de acceso de nginx. Las copias de recuperación no sustituyen a una lectura en directo.

Desde esta carpeta, `python -m unittest -v test_host test_reader test_trafico` ejecuta las pruebas aisladas con Python 3.11 o posterior.
