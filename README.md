# Ciudad crítica · plantilla de servicio · PE3 · Sistemas Distribuidos · UDIT

Punto de partida para vuestro servicio de la ciudad. **Lo común ya está hecho y probado**; vosotros
programáis vuestro dominio en `app/src/<vuestra-carpeta>/dominio.py` siguiendo vuestra ficha y vuestro contrato OpenAPI.

## Arrancar en local (5 minutos)

```bash
cp .env.example .env                 # y poned vuestro SERVICIO y PAREJA
docker compose --profile dev up -d --build   # 2 réplicas + nginx (puerto 80) + identidad falsa (9000)
curl localhost/salud/listo
TOKEN=$(curl -s -XPOST localhost:9000/v1/tokens -H 'content-type: application/json' \
        -d '{"usuario":"ana","clave":"dev"}' | python -c "import sys,json;print(json.load(sys.stdin)['token'])")
curl -XPOST localhost/v1/registros -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: k1" \
     -H 'content-type: application/json' -d '{"texto":"hola","importe_cent":100}'
```

Sin Docker: `pip install -r requirements.txt`, `python dev/identidad_falsa.py` y
`DB_RUTA=./datos.db uvicorn app.main:app --port 8000`.

Pruebas: `python -m pytest -q` (también en GitHub Actions en cada push).

## Qué hay

| Fichero                                    | Qué hace                                                                                                             | Sesión   |
| ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | -------- |
| `app/main.py`                              | Contrato común: `/salud/vivo`, `/salud/listo`, `/info`, `/metricas`, `/v1/auditoria`, `/v1/eventos`. **No se toca.** | S7, S11  |
| `app/src/<carpeta>/dominio.py`             | **Lo vuestro.** Se elige con `DOMINIO_CARPETA` (ver abajo)                                                           | —        |
| `app/dominio.py`                           | Cargador: importa el dominio de `DOMINIO_CARPETA`, o el ejemplo si está vacía                                        | —        |
| `app/dominio_ejemplo.py`                   | Ejemplo con todas las piezas: copiadlo a vuestra carpeta                                                             | —        |
| `app/comun/auth.py`                        | Tokens RS256 verificados en local con JWKS en caché (si Identidad cae, seguís)                                       | S2       |
| `app/comun/idempotencia.py`                | Idempotency-Key en la misma transacción que el efecto                                                                | S7       |
| `app/comun/cliente.py`                     | Llamadas a otros servicios: plazo, reintentos con jitter, cortacircuitos                                             | S2, S10  |
| `app/comun/eventos.py`                     | Outbox: eventos que no se pierden aunque el destino esté caído                                                       | S8       |
| `app/comun/proteccion.py`                  | Id de petición, métricas RED, límite por cliente (429), cuerpo máximo (413)                                          | S10, R4  |
| `app/comun/db.py`                          | SQLite compartido por las réplicas, WAL y BEGIN IMMEDIATE                                                            | S7, S9   |
| `compose.yaml`, `nginx.conf`, `Dockerfile` | 2 réplicas, balanceador con límites, salud y reinicio                                                                | S10, S11 |
| `dev/identidad_falsa.py`                   | Identidad de mentira para no depender de la pareja 1 al desarrollar                                                  | —        |
| `.github/workflows/ci.yml`                 | Pruebas y build en cada push                                                                                         | R5       |
| `EVIDENCIAS.md`                            | Hito → commit → prueba → captura. Se rellena durante el proyecto                                                     | —        |

## Cargar el dominio de vuestro equipo

`app/main.py` no se toca: el dominio se elige con la variable `DOMINIO_CARPETA` del `.env`, que es el
nombre de vuestra carpeta en `app/src/`:

```bash
DOMINIO_CARPETA=10-Aseguradore-de-salud
```

- La carpeta necesita un `dominio.py` con `ESQUEMA`, `DEPENDENCIAS`, `router`, `auditoria(c)` y
  `al_recibir_evento(c, evento)` (mirad `app/dominio_ejemplo.py`).
- Se carga como el paquete `equipo`, así que dentro funcionan los imports relativos (`from . import polizas`).
- Vacía o sin definir: se carga el ejemplo. Si la carpeta no existe o le falta `dominio.py`, el servicio no arranca.
- Sin Docker: `DOMINIO_CARPETA=10-Aseguradore-de-salud uvicorn app.main:app --port 8000`.

## Desplegar en la máquina de la ciudad

El profesor os da una máquina, su IP y vuestro `ciudad.json` (dónde está cada servicio). Entrad por SSH
con vuestra clave, clonad el repositorio, copiad `ciudad.json` y vuestro `.env` (con `CIUDAD_JSON=/app/ciudad.json`
montado como volumen o las `URL_*` sueltas) y `docker compose up -d --build`.

## Para subir nota (opcionales)

PostgreSQL en lugar de SQLite · límite de peticiones compartido entre réplicas (Redis) · OpenTelemetry y
trazas · despliegue sin cortes (actualización rodante) · Kubernetes.

## LISTA DE EQUIPOS:

Equipo 01: Identidad Digital

- Diego Martinez Herrero (@diegomartinezh)
- Arseniy Lugovoy (@ATIaas)

Equipo 02: Notificaciones

- Lucía Santamaría
- Manuel Bayo (@munolioo)

Equipo 03: Pasarela de Pagos

- Pablo Novoa (@PRNovoa)
- Gonzalo Pérez Fernández-Corugedo (@gpfc-git)

Equipo 04: Banco A

- Miguel Canals (@anti-miguel)
- Carlos Parra (@carlos4885)

Equipo 05: Agencia Tributaria

- Rodrigo García (@nbfrodri)
- Marcos Jiménez (@mark3ster)
- Lucas Carvalho (@lucashcarvalhos)

Equipo 08: Hospital

- Kevin Yicheng Zhang (@ankel0331)
- Andrea Ávila (@Andreavilaro0)

Equipo 10: Aseguradora de Salud

- Alejandro Blanco (@alexxblaro16)
- Iván Herrera (@Gonsiii11)

Equipo 12: Centro de Emergencias 112

- Jorge Tort (@Jorgegit207)
- Miguel Tort
