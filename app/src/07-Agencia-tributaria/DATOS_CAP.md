# Datos de Hacienda: copia de seguridad y decisión CAP (S9)

## Dónde viven los datos

Un único SQLite (`/data/servicio.db`) en el volumen `datos` de la máquina, compartido por las dos réplicas.
Modo WAL y cada escritura dentro de `BEGIN IMMEDIATE`: una escritura cada vez, sin carreras (S5/S6).
La tabla `declaraciones` es a la vez los datos y la cola: nada importante vive en memoria.

## Decisión CAP

**Dentro de Hacienda elegimos consistencia (C). Entre servicios, disponibilidad (A) con consistencia eventual.**

| Dónde | Elegimos | Por qué | Lo que pagamos |
|---|---|---|---|
| La base de datos de Hacienda | **C**: una sola copia de los datos, transacciones serializadas | Es dinero: «una declaración repetida cuenta una vez y se cobra una vez». Con dos copias escribibles se podría aceptar la misma declaración en las dos durante una partición y cobrarla dos veces. | Si se cae la máquina o el disco, Hacienda deja de atender hasta restaurar. Y restaurar cuesta datos: las declaraciones aceptadas después de la última copia desaparecen aunque el cliente recibiera su 202, y Hacienda olvida los cobros hechos en ese rato (Pagos sí los tiene). |
| Hacienda ↔ Pagos | **A**: la declaración se acepta (202) y se resuelve aunque Pagos no responda; el cobro queda `pendiente` y se reintenta con la misma `Idempotency-Key` | El reto es no perder ninguna declaración el último día. Esperar a Pagos para responder haría que su caída tirase también a Hacienda. | Durante un rato el cobro va por detrás de la declaración (`cobros_pendientes` > 0). La idempotencia evita el cobro doble al reintentar. |
| Banco → Hacienda (`movimiento.registrado`) | **A**: el Banco sigue funcionando aunque Hacienda caiga; los eventos esperan en su outbox | El Banco no debe depender de Hacienda. | La situación de un contribuyente puede ir con retraso. Una retención que llega después de resolver la declaración no la recalcula (ver `INTERFAZ.md`). |
| Hacienda → Notificaciones (`declaracion.resuelta`) | **A**: outbox y reintentos | Que Notificaciones caiga no puede frenar la cola. | El aviso llega tarde, pero llega una sola vez. |

Durante una partición entre servicios, cada uno sigue atendiendo lo suyo y se pone al día después
(outbox, reintentos, cobros pendientes). Dentro de Hacienda no hay partición posible: los datos están en un solo sitio.

## Cuánto podemos perder y cuánto tardamos en volver

Como no hay réplica de datos, la protección contra perderlos es la copia de seguridad
(`copia_seguridad.py`, probada en `tests/test_e07_copia.py`).

- **Cómo se copia:** con la API de copia de SQLite, en caliente y sin parar el servicio. La copia incluye todo lo confirmado y nada a medias, aunque las réplicas estén escribiendo. Se verifica con `integrity_check` antes de darla por buena.
- **Cada cuánto (RPO):** una copia cada 15 minutos con cron. Como mucho se pierden 15 minutos de datos (ver «Lo que pagamos» arriba). Se guardan las 24 últimas (6 horas) en el volumen y las 192 últimas (2 días) fuera de él.
- **Cuánto se tarda en volver (RTO):** unos segundos de parada (probado: 9 s entre `stop` y `start`) más lo que se tarde en decidir qué copia usar.
- **Deshacer:** `restaurar` no borra la base que había. La deja como `servicio.db.antes-<fecha>`, así que una restauración equivocada se deshace restaurando ese fichero. Funciona también si la base está dañada y no se puede abrir: se aparta tal cual. Esos ficheros no se borran solos: cuando se compruebe que el servicio va bien, se quitan a mano de `/data`.
- **Dónde:** en `/data/copias`, que está en el mismo volumen que la base de datos, y además en `~/copias`, fuera del volumen: `operacion/sacar_copias.sh` saca la última después de cada copia y la comprueba otra vez. Así un `docker compose down -v` o un volumen dañado no se lleva la base de datos y sus copias a la vez. Las dos carpetas están en el mismo disco: no protegen de perder la máquina. Por eso hay que traerse copias al portátil (último paso de abajo).

### Órdenes

En la máquina, en la carpeta del proyecto:

```bash
# copia en caliente
docker compose exec -T api python app/src/07-Agencia-tributaria/copia_seguridad.py copiar

# comprobar una copia
docker compose exec -T api python app/src/07-Agencia-tributaria/copia_seguridad.py verificar /data/copias/hacienda-AAAAMMDD-HHMMSS-XXXXXX.db

# restaurar: con el servicio parado, en un contenedor de un solo uso con el mismo volumen
docker compose stop api
docker compose run --rm --no-deps api python app/src/07-Agencia-tributaria/copia_seguridad.py restaurar /data/copias/hacienda-AAAAMMDD-HHMMSS-XXXXXX.db --forzar
docker compose start api
```

Copia automática cada 15 minutos, y después se saca del volumen a `~/copias` (`crontab -e` en la máquina; cambiad la ruta si el proyecto está en otra carpeta):

```cron
*/15 * * * * cd ~/proyecto_sistemas_distribuidos && docker compose exec -T api python app/src/07-Agencia-tributaria/copia_seguridad.py copiar >> ~/copias.log 2>&1 && sh app/src/07-Agencia-tributaria/operacion/sacar_copias.sh >> ~/copias.log 2>&1
```

Sacar las copias de la máquina. En `~/copias` (fuera del volumen y de la carpeta del repositorio) ya están: las deja el cron. A mano se hace con:

```bash
sh app/src/07-Agencia-tributaria/operacion/sacar_copias.sh
```

**Desde el portátil** se traen con `scp` (la IP de la máquina no se escribe en el repositorio):

```bash
mkdir -p copias-hacienda
scp "ubuntu@<ip-de-la-maquina>:~/copias/hacienda-*.db" ./copias-hacienda/
```

## Qué haríamos con más tiempo

Cambiar SQLite por PostgreSQL con una réplica en otra máquina (sesión 9). Se recupera antes, pero
con réplica síncrona cada escritura espera a la otra máquina, y con asíncrona se pueden perder
las últimas escrituras si cae la principal. Para el tamaño de la ciudad, una sola base de datos
con copias frecuentes nos parece el equilibrio correcto.
