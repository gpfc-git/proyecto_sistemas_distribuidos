# Operación y guardias · e07 · Hacienda (P05)

Guía corta para las guardias del 14 al 17 de diciembre (9:00 a 21:00) y para el día 18.
La IP de la máquina no se escribe aquí (no va a Git). En tu PC, ponla una vez en la terminal:

```bash
export EC2=<ip de nuestra máquina>      # la tenemos en el chat del equipo
```

Todos los comandos «en la EC2» se lanzan desde `~/proyecto_sistemas_distribuidos`.

## Qué hay en esta carpeta

| Fichero | Para qué |
|---|---|
| `compose.override.yaml` | Lo nuestro encima del `compose.yaml` común: healthcheck de nginx (S11), nuestro `nginx.conf`, el montaje de `ciudad.json`, el panel y el tope de los registros de Docker |
| `nginx.conf` | El común más registros JSON (R4), límite por token de 20 pet/s, 429/413/503 en JSON con `Retry-After` y `/salud` sin límite (S10) |
| `panel/` | Panel RED y alertas, en Python sin librerías (R4) |
| `compose.carga.yaml`, `carga/` | Modo carga: Identidad, Pagos y Notificaciones falsos, base de datos aparte y el guion de k6 (S10) |
| `desplegar.sh` | Versión nueva sin cortes, réplica a réplica |
| `sacar_copias.sh` | Saca del volumen a `~/copias` la última copia de seguridad, comprobada. Lo lanza el cron después de cada copia (ver `DATOS_CAP.md`) |
| `guardar_registro_nginx.sh` | Guarda fuera del volumen lo nuevo del registro de nginx, un `.json.gz` por día en `~/registros_nginx`. Lo lanza el cron cada minuto |
| `panel/reconstruir.py` | Sirve el panel con los datos guardados de un minuto, para sacar su imagen después (R4) |
| `comprobar_ciudad.py` | Comprueba que hablamos con la ciudad: token de servicio, salud de Pagos, Notificaciones y Banco, y `HACIENDA_IBAN` |

## Preparar la máquina (una sola vez)

El `.env` de la EC2 (fuera de Git) lleva esta línea, que hace que `docker compose` junte solo el común y el nuestro:

```
COMPOSE_FILE=compose.yaml:app/src/07-Agencia-tributaria/operacion/compose.override.yaml
```

Si en la raíz quedan el `compose.override.yaml` y la carpeta `e07/` que copiamos a mano antes de tener esto en Git, hay que quitarlos (`rm -r compose.override.yaml compose.carga.yaml e07`): si no, el panel y nginx seguirían leyendo los ficheros viejos.

```bash
docker compose config --quiet && echo OK
docker compose up -d --build
sleep 40; docker compose ps          # api-1, api-2 y lb (healthy); panel Up
```

## De dónde salen las URL de los demás servicios

Las réplicas leen el `ciudad.json` de la raíz del repo: `compose.override.yaml` lo monta y fija `CIUDAD_JSON`. Identidad va aparte, con `IDENTIDAD_URL` en el `.env`.

- Una variable `URL_PAGOS`, `URL_NOTIFICACIONES` o `URL_BANCO` en el `.env` gana a `ciudad.json`, **también si está vacía**: una línea `URL_NOTIFICACIONES=` sin valor deja ese servicio sin URL. En el `.env` solo deben estar las que se quieran forzar.
- Mientras una URL siga con el marcador `<IP_...>`, ese servicio cuenta como caído: los cobros y los eventos quedan pendientes y se reintentan solos.
- En modo carga no se lee `ciudad.json` (`compose.carga.yaml` lo deja vacío): la carga nunca sale hacia los servicios reales.

La configuración se lee al arrancar. Cuando un equipo ponga su URL en `ciudad.json`: traer `main` a `e07/main`, `git pull` en la EC2 y después:

```bash
python3 -m json.tool ciudad.json >/dev/null && echo "ciudad.json válido"     # si da error, no sigas: una réplica que se reinicie no arrancaría
sh app/src/07-Agencia-tributaria/operacion/desplegar.sh
docker compose exec -T api python app/src/07-Agencia-tributaria/operacion/comprobar_ciudad.py
```

## Comprobar que hablamos con la ciudad

En la EC2, cuando Identidad nos registre o cambie el `.env`:

```bash
docker compose exec -T api python app/src/07-Agencia-tributaria/operacion/comprobar_ciudad.py
```

Sin opciones solo lee: pide el token de servicio, mira `/salud/listo` de Pagos, Notificaciones y Banco y comprueba que hay `HACIENDA_IBAN`. Cada línea sale con `[OK ]` o `[MAL]` y lo que falta.

- `--abrir-cuenta` abre la cuenta de Hacienda en el Banco y enseña el IBAN para el `.env`. Repetirlo devuelve la misma cuenta.
- `--declaracion` presenta una declaración de prueba y espera al cobro. Necesita un ciudadano: `-e CIUDADANO=... -e CIUDADANO_CLAVE=... -e CIUDADANO_IBAN=...` detrás de `exec -T`.

## Desplegar una versión nueva sin cortar el servicio

La sonda mira `/salud/listo` cada 2 s, así que no se usa `docker compose up -d --build` a secas: recrea las dos réplicas a la vez.

```bash
git pull
sh app/src/07-Agencia-tributaria/operacion/desplegar.sh
```

El script construye la imagen y, por cada réplica vieja: arranca una nueva, espera a que esté `(healthy)`, recarga nginx para que la vea, para la vieja con `SIGTERM` (termina lo que tiene en curso) y vuelve a recargar nginx. Si la nueva no llega a estar sana en 90 s, la quita y se detiene: sigue atendiendo la versión anterior.

Probado en local pasando de v1 a v2 con tráfico continuo: 17 s y 720 de 720 respuestas 200. En la EC2, el 12 de diciembre: 19 s y 93 de 93 respuestas 200 en `/salud/listo`.

- Las réplicas pasan a llamarse `api-3`, `api-4`… Es normal.
- Si solo cambia el panel: `docker compose restart panel`. Haz antes la captura: al reiniciar se vacía la ventana de 15 minutos.
- Si el `git pull` (o la vuelta atrás) toca `nginx.conf`, `desplegar.sh` no lo aplica: hay que hacer además lo del apartado siguiente.
- Para volver atrás: `git checkout <commit bueno>` y otra vez `desplegar.sh`.

### Si cambia `nginx.conf`

Recargar nginx no basta. El fichero va montado suelto y, después del `git pull`, el contenedor sigue viendo el antiguo hasta que se reinicie o se recree: `nginx -s reload` vuelve a cargar la configuración vieja. `desplegar.sh` solo recarga, así que tampoco aplica el fichero nuevo, ni lo deshace al volver atrás.

Ojo: el fichero nuevo queda esperando. Si el balanceador se reinicia por lo que sea (una caída, un reinicio de la máquina), arranca con él, y si está mal no levanta. Por eso hay que validarlo en cuanto el `git pull` traiga un `nginx.conf` nuevo, aunque no se vaya a aplicar todavía:

```bash
docker compose run --rm --no-deps -T lb nginx -t     # con al menos una réplica en marcha
```

Aplicarlo corta el servicio alrededor de 1 s (medido en la EC2): en ese rato las conexiones se rechazan, sin 503 en JSON, y el panel puede anotar un fallo de la sonda. Mejor fuera de un ataque. Desde la raíz del repo:

```bash
# valida, recrea el balanceador y comprueba que usa el fichero del disco.
# Si un paso falla, la cadena se para: con un fichero mal escrito el balanceador no se toca
docker compose run --rm --no-deps -T lb nginx -t &&
docker compose up -d --force-recreate --no-deps lb &&
docker compose exec -T lb cat /etc/nginx/nginx.conf | diff -q - app/src/07-Agencia-tributaria/operacion/nginx.conf &&
echo "OK: el balanceador usa el nginx.conf del disco"
```

## Abrir el panel por túnel SSH

El panel solo escucha en `127.0.0.1:8081` de la EC2. No hay ningún puerto abierto en AWS: se ve por un túnel.

```bash
ssh -N -L 8081:127.0.0.1:8081 ubuntu@$EC2     # en tu PC; déjala abierta
```

La orden se queda «colgada» sin escribir nada: es lo correcto, el túnel está abierto. Abre **http://127.0.0.1:8081** en el navegador.

Si no funciona, por este orden:

| Qué pasa | Qué es | Qué hacer |
|---|---|---|
| `Permission denied (publickey)` | No has escrito la frase de paso de tu clave, o la máquina no la acepta | Si tu clave tiene frase de paso, SSH la pide al conectar; cárgala una vez con `ssh-add ~/.ssh/id_ed25519`. Si sigue fallando, `ssh -v ubuntu@$EC2` enseña qué clave ofrece: tiene que ser la que enviamos al profesor |
| `Connection timed out` | IP equivocada o el puerto 22 no llega desde tu red | Comprueba `$EC2`; prueba con otra red (datos del móvil) |
| `bind: Address already in use` | Ya tienes algo en el 8081 de tu PC (otro túnel) | Cierra el otro túnel o usa `-L 8082:127.0.0.1:8081` y abre el 8082 |
| El navegador no carga o pasa a `https` | El navegador fuerza https | Escribe la dirección entera con `http://`; en Brave, quita los escudos para esa página |
| `channel 2: open failed: connect failed` | El panel no está arrancado en la EC2 | En la EC2: `docker compose ps panel` y `docker compose logs --tail 20 panel`. Si no existe, falta la línea `COMPOSE_FILE` en el `.env` |
| Carga, pero sale vacío | No hay tráfico, o nginx no escribe el registro | En la EC2: `curl -s localhost/info` y `docker compose exec lb ls -l /var/log/nginx/e07/` |

Comprobación rápida sin navegador, en la EC2: `curl -s 127.0.0.1:8081/datos | head -c 300`.

## Lo que se guarda solo (cron de la máquina)

Cuatro líneas en `crontab -e`. Todo queda en la carpeta personal, fuera de los volúmenes de Docker y del repositorio; sigue en el mismo disco, así que no protege de perder la máquina.

| Qué | Cada cuánto | Dónde | Para qué |
|---|---|---|---|
| Copia de la base de datos, y la última fuera del volumen | 15 min | `/data/copias` y `~/copias` | S9 (ver `DATOS_CAP.md`) |
| Datos del panel: el resumen de los últimos 15 minutos | 1 min | `~/panel_historial` | Sacar la imagen del panel de cualquier minuto, después (R4) |
| Borrado de los datos del panel de más de 7 días | Cada día, 03:17 | `~/panel_historial` | Que no crezca sin fin |
| Registro de nginx, petición a petición | 1 min | `~/registros_nginx` | El panel vacía `acceso.json` al llegar a 50 MB; aquí queda entero, con IP, ruta, código y `User-Agent` |

```cron
*/15 * * * * cd ~/proyecto_sistemas_distribuidos && docker compose exec -T api python app/src/07-Agencia-tributaria/copia_seguridad.py copiar >> ~/copias.log 2>&1 && sh app/src/07-Agencia-tributaria/operacion/sacar_copias.sh >> ~/copias.log 2>&1
* * * * * mkdir -p ~/panel_historial && curl -s -m 20 "http://127.0.0.1:8081/datos?15" | gzip > ~/panel_historial/$(date -u +\%Y\%m\%d-\%H\%M).json.gz
17 3 * * * find ~/panel_historial -name "*.json.gz" -mtime +7 -delete
* * * * * cd ~/proyecto_sistemas_distribuidos && sh app/src/07-Agencia-tributaria/operacion/guardar_registro_nginx.sh >> ~/registros_nginx.log 2>&1
```

Sacar la imagen del panel de un minuto pasado, desde el portátil (la hora del nombre es UTC):

```bash
scp ubuntu@$EC2:panel_historial/20261214-1457.json.gz .
python app/src/07-Agencia-tributaria/operacion/panel/reconstruir.py app/src/07-Agencia-tributaria/operacion/panel/panel.html 20261214-1457.json.gz 8757
# abrir http://127.0.0.1:8757 y capturar. En el pie de la imagen hay que decir que está reconstruida con datos reales
```

Buscar en el registro guardado, en la EC2:

```bash
zcat ~/registros_nginx/acceso-20261215.json.gz | grep '"codigo":5'
```

## Tres terminales durante la guardia

1. **El panel** (túnel de arriba). Haz una captura en cuanto salte algo: es la evidencia de R4 y de la defensa.
2. **Estado y memoria**, en la EC2:
   ```bash
   watch -n 2 'docker compose ps --format "table {{.Name}}\t{{.Status}}"; echo; docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"'
   ```
3. **Registros, solo lo importante**, en la EC2 (`sudo apt install -y jq` una vez):
   ```bash
   docker compose logs -f --no-log-prefix api | jq -cR 'fromjson? | select(.nivel != "INFO" or (.codigo // 0) >= 500)'
   ```
   Para seguir una petición: `docker compose logs api lb | grep <id_peticion>` (el id sale en la tabla de errores del panel).

## Alertas: qué significan y qué hacer

Las del panel salen en el banner rojo, en `docker compose logs panel | grep ALERTA` y, si hay `ALERTA_WEBHOOK` en el `.env`, en Discord.

| Alerta | Salta cuando | Suele ser | Qué hacer |
|---|---|---|---|
| `replica_no_lista` | Una réplica no responde 200 en `/salud/listo`, o hay menos de 2 | Han matado una réplica | Nada los primeros 30 s: Docker la reinicia sola y la otra atiende. Si no vuelve: `docker compose ps` y `docker compose logs --tail 50 api`; si se paró a mano, `docker compose start api` |
| `servicio_caido` | `/salud/listo` por el balanceador falla 3 veces seguidas | Las dos réplicas caídas, o nginx | Lo ve la sonda: es lo más urgente. `docker compose ps`; `docker compose up -d` levanta lo que falte. Si es nginx: `docker compose logs --tail 20 lb` |
| `errores_5xx` | Más del 5 % de 5xx en el último minuto | Réplicas cayendo o un fallo del código | Mira la tabla de errores del panel y sigue un `id_peticion` en los registros. Si empezó tras un despliegue, vuelve al commit anterior |
| `latencia_p99` | p99 por encima de 1000 ms en el último minuto | Carga cerca del límite de la máquina o latencia inyectada | Mira CPU y memoria (terminal 2). Si hay muchos 429, nos estamos protegiendo: no tocar. Si una dependencia va lenta, el cortacircuitos la aparta solo |
| Cobros atascados (`GET /v1/alertas`, de `alerta.py`) | 10 o más cobros con 3 fallos contra Pagos | Pagos (P03) caído o lento | Nada: es el modo degradado. Las declaraciones siguen entrando con 202 y los cobros se reintentan solos. Avisar a P03 si dura |

Lo que se ve y no es una alerta:

| En el panel | Qué es |
|---|---|
| Mucho naranja (429) y poco rojo | Carga por encima del límite: nos protegemos bien |
| Cortacircuitos abierto en *Dependencias* | Esa dependencia falla: modo degradado |
| *Outbox pendientes* creciendo | Notificaciones no recibe eventos: se reenvían solos cuando vuelve |

Si algo se rompe de verdad (la máquina no arranca, disco lleno), se avisa al profesor: regla 13.

## Qué nos puede hacer el profesor y qué nos protege

| Ataque | Qué nos protege | Dónde mirar |
|---|---|---|
| Carga por escalones | La API solo inserta y responde 202; la cola calcula y cobra a su ritmo | Panel: peticiones/s y p99; auditoría: `en_cola` baja sola |
| Estrés (por encima de la capacidad) | Límite por token (20 pet/s) y por IP (50 pet/s, ráfaga de 100) en nginx, más la cubeta de la app: 429 con `Retry-After` en vez de tumbar las réplicas. `/salud` no tiene límite, así que la sonda no se lleva un 429 | Panel: 429 en naranja, 5xx a 0 |
| DDoS (muchas conexiones o cuerpos grandes) | Límite por IP de 50 pet/s, que también cuenta las peticiones sin token; `limit_conn` por IP, cuerpo máximo de 64 kB (413), plazos de 5 s para cabeceras y cuerpo, memoria y CPU limitadas por contenedor | `docker stats`; registros del lb |
| Movimiento lateral | Solo está publicado el puerto 80. El panel y la identidad falsa escuchan en `127.0.0.1`. Todo `/v1` pide token RS256 y se comprueba el rol y el dueño del recurso (403). `movimiento.registrado` solo se acepta con `origen: "banco"` (403 a los demás); el origen lo escribe quien envía, así que no basta hasta que el código común compruebe también el token. La API corre sin privilegios (`USER app`). Los secretos están en el `.env`, fuera de Git | Registros: 401 y 403 con su `id_peticion` |
| Caída de réplicas | 2 réplicas, `restart: unless-stopped`, healthcheck, nginx reintenta en la otra | Alerta `replica_no_lista` |
| Caída de Pagos o Notificaciones | Cortacircuitos, cobro pendiente con reintentos y outbox | `cobros_pendientes` y `eventos_pendientes` en auditoría |

## Modo carga: pasar y volver

Sirve para lanzar nuestra propia prueba de carga sin tocar a otros grupos (regla 1): Identidad, Pagos y Notificaciones son falsos y están dentro de nuestra máquina, y la base de datos es otra (`datos_carga`). **Mientras dura, el servicio no habla con la ciudad: no se hace desde el lunes 14 a las 9:00.**

Pasar a modo carga, en la EC2:

```bash
O=app/src/07-Agencia-tributaria/operacion
C="-f compose.yaml -f $O/compose.override.yaml -f $O/compose.carga.yaml --profile dev"
docker compose $C up -d --build
sleep 40; docker compose $C ps      # api x2 y lb (healthy); panel, servicio-falso e identidad-falsa Up
```

Que `identidad-falsa` salga *unhealthy* es normal: hereda el healthcheck de la imagen, que mira el puerto 8000.

Túneles, en tu PC (el 9000 es para que k6 pida tokens a la identidad falsa):

```bash
ssh -N -L 9000:127.0.0.1:9000 -L 8081:127.0.0.1:8081 ubuntu@$EC2
```

Lanzar la carga, en tu PC, desde la raíz del repo (unos 9 minutos):

```bash
docker run --rm -i --network host -e BASE=http://$EC2 -e MAX=40 grafana/k6 run -q - < app/src/07-Agencia-tributaria/operacion/carga/plazo.js
```

`MAX` es el ritmo del último escalón en pet/s. Medido el 11 de diciembre: hasta unos 40 pet/s no hay errores (p99 por debajo de 1 s); a 60 pet/s el p99 pasa de 1 s y a 80 pet/s aparecen 503, porque las réplicas llegan a su tope de CPU (0,75 cada una). Al acabar, k6 imprime el resumen y la auditoría de antes y de después: las declaraciones aceptadas (202) tienen que ser las mismas que suben en `declaraciones`, con 0 errores 5xx y 0 repeticiones «con otro id».

Para simular Pagos caído durante la carga: `docker compose $C stop servicio-falso; sleep 60; docker compose $C start servicio-falso`. Para un Pagos lento: `RETARDO_PAGOS_MS=300` delante del `up`.

Volver al modo normal, en la EC2:

```bash
docker compose $C down              # no borra volúmenes: los datos de verdad siguen en «datos»
docker compose up -d
sleep 40; docker compose ps         # todo (healthy), otra vez con la Identidad de verdad
```

Comprueba después que vuelve a hablar con la ciudad: `curl -s localhost/salud/listo` y `curl -s localhost/info`.
