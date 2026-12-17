# Ciudad de Hospital

Panel privado de observación y presentación. Usa Three.js 0.187.0 (MIT), descargado con integridad SHA-512 fijada. No requiere Blender ni servicios de pago.

## Arranque del laboratorio

Desde la raíz del repositorio:

```sh
docker compose -f app/src/08-Hospital/observabilidad/compose.yaml up -d --build
```

Abre http://127.0.0.1:18766 en el VPS. Para verlo desde tu computadora:

```sh
ssh -N -L 18866:127.0.0.1:18766 hospital-vps
```

Luego abre http://127.0.0.1:18866. Los puertos se publican solo en loopback. No expongas este panel con un túnel público: no tiene inicio de sesión propio.

La pantalla indica "Laboratorio · datos de prueba". El entorno usa identidad falsa, dos réplicas de Hospital, una base de datos de prueba y dependencias simuladas. No llama a los otros equipos.

## Presentación táctil

"Modo presentación" amplía el texto y solicita pantalla completa. "Ciudad 3D", "Hospital" y "Peticiones" cambian la vista. Los botones + y − permiten acercar sin rueda de mouse. Arrastrar gira la ciudad.

"Iniciar demostración" ejecuta un recorrido finito: una consulta sin credencial recibe 401, se registra un paciente ficticio, se ingresa, se consultan las camas y se registra el alta. Al terminar normalmente, la cama vuelve a quedar libre. Si el recorrido falla, revisa el registro y las camas antes de repetir: no se afirma que haya terminado.

"Pausar animación" solo detiene los pulsos visuales. No pausa Hospital ni las consultas del observador. Se respeta la preferencia del navegador de reducir movimiento.

## Qué representa la ciudad

Un pulso representa una operación HTTP que ya terminó, observada desde Hospital. La animación dura dos segundos para que pueda seguirse; no reproduce la velocidad real de la red. Una actualización puede tardar varios segundos. No es una captura de paquetes TCP.

Los edificios muestran relaciones del proyecto. Identidad y Emergencias pueden permanecer sin pulsos: no se intercepta todo su tráfico. Las entradas a Hospital se etiquetan "Clientes", porque el observador no verifica qué servicio las originó. No se atribuye una petición a Emergencias a partir de datos sin verificar.

La columna "Qué está pasando" explica el código HTTP y conserva la ruta, duración y réplica. Una respuesta 200 de Aseguradora no demuestra por sí sola que haya cobertura. Una respuesta 201 repetida tampoco demuestra que se haya creado otro ingreso.

## Cómo se conectan las piezas

```text
Petición HTTP
    |
servidor.py: mide la entrada o la llamada saliente
    |
registro.py: guarda metadatos reducidos en SQLite
    |
panel.py: lee el registro, las camas y las métricas por réplica
    |
panel.js: escribe el relato y los datos
    |
ciudad.js: dibuja el edificio y anima el pulso
```

La entrada opcional `servidor.py` envuelve la aplicación común. Instrumenta `cliente.llamar` durante su ciclo de vida y restaura la función al cerrar. No se cambian los archivos comunes ni los de Kevin. Las llamadas directas a httpx fuera de ese cliente no aparecen como llamadas salientes. Un registro saliente corresponde a una llamada lógica; sus reintentos internos no son pulsos separados.

El vigía consulta salud y métricas de cada réplica cada dos segundos. Guarda un historial acotado en memoria. Las tasas incluyen las sondas; p99 se muestra por réplica y no se promedian percentiles. Reiniciar el panel vacía ese historial.

La lectura de camas utiliza una conexión SQLite con `mode=ro`. El volumen se monta con escritura para que SQLite pueda gestionar sus archivos auxiliares WAL; el panel no ejecuta sentencias de modificación en la base de Hospital.

## Registro y límites

Se conservan hasta 2000 observaciones y se muestran las últimas 200. No es un archivo de auditoría permanente. El registro tiene un límite de páginas SQLite y un límite de tamaño del WAL después de sus puntos de control. Los logs de Docker rotan a 2 MB, con dos archivos por servicio.

Se guardan método, ruta normalizada, estado HTTP, duración, réplica, traza y bytes observados. No se guardan cuerpos, cabeceras, tokens, nombres de pacientes ni parámetros de URL. Las rutas dinámicas se convierten en plantillas como `/v1/pacientes/{id}/historia`. En esta entrada opcional se desactiva el log HTTP común, que contiene las rutas originales.

Los bytes de entrada son los que la aplicación leyó del cuerpo. Si rechaza antes de leerlo, el valor puede ser cero. Los bytes de respuesta son los del cuerpo observado, no incluyen cabeceras, TCP ni TLS. En las llamadas salientes, la entrada no se mide y se muestra "No medidos".

Los rechazos producidos dentro de la aplicación se registran. Los que ocurren antes de llegar a ella, por ejemplo en Nginx, no aparecen aquí. Si falla el almacenamiento, se escribe un aviso de consola y la petición de Hospital continúa; por tanto, un registro vacío no demuestra que no haya habido tráfico.

El navegador limita a 24 los pulsos simultáneos para mantener la fluidez. El registro sigue siendo la referencia para contar operaciones. Si WebGL no está disponible, los datos y el relato siguen funcionando.

## Simuladores

Aseguradora admite la póliza ficticia `poliza-demo`. El modo se elige al arrancar: `normal`, `sin_cobertura`, `no_disponible` o `lento`. Son respuestas controladas del simulador; no se provoca un fallo en otro equipo.

```sh
SIM_MODO=no_disponible docker compose -f app/src/08-Hospital/observabilidad/compose.yaml up -d simulador
```

Para volver al estado normal:

```sh
SIM_MODO=normal docker compose -f app/src/08-Hospital/observabilidad/compose.yaml up -d simulador
```

El receptor POST /v1/notificaciones del simulador es básico y no certifica el contrato de Notificaciones. La integración con el equipo real se comprueba por separado.

## Comprobaciones

```sh
.venv/bin/python -m pytest -q tests/test_e08_observabilidad.py
.venv/bin/python -m pytest -q tests/test_e08_*.py
```

Las pruebas específicas verifican normalización y retención, captura de rechazos sin copiar contenido sensible y protección del panel frente a hosts ajenos. El recorrido de navegador comprueba ciudad, detalle, tabla, controles táctiles y finalización de la demostración.

## Procedencia

- Three.js: https://github.com/mrdoob/three.js (MIT). La licencia se conserva junto a los módulos descargados.
- Se revisaron Uptime Kuma, Gatus y Grafana Infinity. La petición posterior de una ciudad 3D llevó a esta vista específica; no es una plantilla de esos productos.
- La ciudad utiliza geometría propia y datos observados. No se descargan modelos 3D ni tipografías de terceros.
