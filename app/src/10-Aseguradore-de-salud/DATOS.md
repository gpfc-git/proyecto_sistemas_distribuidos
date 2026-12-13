# Datos · Aseguradora (E10 / P07) · Hito S9

## Dónde están los datos
Un único SQLite (`/data/servicio.db`, modo WAL) en el volumen de Docker `datos`, compartido por las dos réplicas.
Escrituras con `BEGIN IMMEDIATE` (una a la vez), así que no hay dos copias de los datos que puedan divergir.

## Decisión CAP
La partición que nos importa no es entre nuestras réplicas (comparten la base), sino con los otros servicios de la ciudad.

| Operación | Elegimos | Por qué |
|---|---|---|
| **Pagar siniestros** (llamar a Pagos) | **Consistencia (CP)** | Es dinero. Si Pagos no responde o la respuesta es dudosa, el siniestro espera (`pendiente`) y se reintenta con la misma clave (`siniestro-<id>`): preferimos pagar tarde a pagar dos veces. La ficha lo permite: «el pago de siniestros puede ir en diferido». |
| **Consultar cobertura** (lo pide el Hospital) | **Disponibilidad (AP)** | Es la operación crítica de la ficha (< 300 ms). Solo lee nuestra base, con caché de 5 s, y valida el token con las claves de Identidad ya descargadas: contesta aunque Pagos o Identidad estén caídos. |

## Qué pasa si se pierde la base de datos
`copia.sh` hace una copia coherente cada hora (cron) **fuera del contenedor**, en `~/copias` (se conservan 48).

- **Datos que se pueden perder (RPO):** como mucho 1 hora.
- **Tiempo para recuperar (RTO):** unos minutos (restaurar la última copia y arrancar).
- **Lo que no se rompe al restaurar:**
  - Un siniestro que ya estaba pagado pero que en la copia sale `pendiente` se vuelve a pedir a Pagos **con la misma clave** (`siniestro-<id>`): Pagos devuelve el mismo pago, no paga dos veces.
  - Un evento procesado **antes** de la copia que vuelva a llegar se ignora (`eventos_recibidos`). Uno procesado **después** sí se volvería a procesar: así se recupera lo perdido sin duplicar (un ingreso = un siniestro).
- **Lo que sí se pierde:** pólizas y siniestros creados después de la última copia. Habría que pedir al Hospital que los reenvíe.
- **Límite:** las copias están en la misma máquina. Protegen si se pierde el volumen o el contenedor, no si se pierde la máquina entera. Para eso habría que sacarlas a otro sitio (por ejemplo, `scp` diario a otro equipo).

### Cómo restaurar
```bash
docker compose stop api
docker compose run --rm --no-deps -v ~/copias:/copias --entrypoint sh api -c '
  cp /data/servicio.db /data/servicio.db.antes-$(date +%Y%m%d-%H%M%S) 2>/dev/null || true
  rm -f /data/servicio.db-wal /data/servicio.db-shm
  cp /copias/aseguradora-AAAAMMDD-HHMMSS.db /data/servicio.db'
docker compose up -d
```