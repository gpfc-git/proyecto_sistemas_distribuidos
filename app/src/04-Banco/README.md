# Banco · P04 · Equipo 04

El banco de la Ciudad crítica: cuentas, saldos y transferencias. El dinero solo entra por depósitos; todo lo demás lo mueve de una cuenta a otra, y después de cualquier prueba cada céntimo tiene que cuadrar.

Equipo: **Miguel** (A · cuentas y transferencias) y **Carlos** (B · pagos, eventos e infraestructura).

| Documento | Qué tiene |
|---|---|
| [EVIDENCIAS.md](EVIDENCIAS.md) | Estado de los 10 hitos, pruebas propias, revisión del 11 y registro del 14 al 18 |
| [ACUERDOS.md](ACUERDOS.md) | Lo pactado con Identidad (P01), Notificaciones (P02), Pagos (P03) y Hacienda (P05) |
| [PE3_Sprints.md](PE3_Sprints.md) | El plan por sprints y lo que está hecho |

[Panel público](https://banco-evo.tailc3d68f.ts.net/panel/) · [QR para la clase](evidencias/QR-panel.svg) · [Cómo leer el panel](panel/README.md) · [Relevo automático comprobado](EVIDENCIAS.md#c5--copia-de-seguridad)

## Qué hace

| Ruta | Quién | Qué hace |
|---|---|---|
| `POST /v1/cuentas` | servicio | Abre una cuenta con saldo 0 y devuelve su IBAN |
| `GET /v1/cuentas/{iban}` | titular o inspector | Saldo y últimos 10 movimientos |
| `POST /v1/depositos` | servicio o inspector | Única forma de que entre dinero |
| `POST /v1/transferencias` | titular | Entre dos cuentas del banco. 409 sin saldo |
| `POST /v1/cargos` | Pagos | Pasa el dinero del pagador a la cuenta puente. 409 sin saldo |
| `POST /v1/abonos` | Pagos | Saca el dinero de la cuenta puente hacia el cobrador. 409 si ese `pago` no tiene cargo suficiente |
| `GET /v1/analitica` | inspector | Resumen por tipo y por hora, cuentas más activas y comprobación de cuadre (S12) |
| `GET /v1/alertas` | inspector | Alertas activas: outbox atascado, dinero descuadrado, saldos negativos (R4) |

Además, el contrato común de la plantilla: `/salud/vivo`, `/salud/listo`, `/info`, `/metricas`, `/v1/auditoria` y `/v1/eventos`.

**Decisiones principales**

- **Libro de movimientos** de solo inserción: de él salen el total depositado, la auditoría, la analítica y los eventos.
- **Cuenta puente** (`ES00BANC0000PUENTEPAGOS`): entre el cargo y el abono de un pago, el dinero espera en ella. La suma de saldos siempre es igual a lo depositado, aunque el abono llegue tarde o no llegue.
- **Saldo nunca negativo**: se comprueba y se descuenta en una sola sentencia (`UPDATE … WHERE saldo_cent >= ?`) dentro de `BEGIN IMMEDIATE`, y la tabla tiene `CHECK (saldo_cent >= 0)`.
- **Eventos a Hacienda por outbox**, en la misma transacción que el movimiento: si Hacienda cae, el dinero se mueve igual y los eventos esperan.
- **Avisos al titular** guardados en la transacción. El pago se confirma sin esperar a que Notificaciones reciba el aviso.
- **Alertas**: un hilo revisa cada 10 s y escribe `ALERTA` en el registro JSON solo al cambiar de estado.

## Ficheros

| Fichero | Qué es |
|---|---|
| `dominio.py` | Todo el banco: esquema, rutas, eventos, avisos, analítica y alertas. En Docker se monta como `app/dominio.py` |
| `local.py` | Arranca el Banco local con la plantilla de desarrollo, sin Docker |
| `s10.py` | En Docker, `app.s10:crear_app` coordina las entregas por cola entre las réplicas Linux con `flock` y agrupa las escrituras en SQLite |
| `ensayo_s10.py` | Prueba aislada con cuatro clientes a través de nginx y parada de una réplica entre lotes |
| `compose.banco.yaml` | Añade el dominio del banco al Compose común |
| `comprobar_contrato.py` | Nuestro comprobador del contrato OpenAPI, ruta por ruta (no es el `conformidad.py` del profesor) |
| `conftest.py` | Reutiliza la preparación de pruebas de `tests/conftest.py` |
| `test_dominio.py` | Cuentas, depósitos, transferencias, cargos, abonos, idempotencia, concurrencia, eventos, avisos y alertas |
| `test_analitica.py` | La analítica y su comprobación de cuadre |
| `test_caos.py` | Matar una réplica en plena carga, con Hacienda y Notificaciones caídas |
| `test_contrato_banco.py` | El comprobador del contrato contra el banco en marcha, en la CI |

## Arrancar en local

Desde la raíz del repo, con el `.venv` activado y `requirements.txt` instalado, en dos terminales:

```powershell
python dev\identidad_falsa.py
```

```powershell
python -m app.src.04-Banco.local
```

El banco queda en `http://127.0.0.1:8000` (rutas en `/docs`) y guarda su base en `banco-local.db`. La identidad falsa acepta cualquier usuario con la clave `dev`; el rol sale del nombre (`servicio-…`, `inspector…`, el resto ciudadano).

Variables útiles: `URL_HACIENDA` (apuntarla a un puerto sin nadie simula Hacienda caída), `ALERTA_OUTBOX_MAX` (límite del outbox para la alerta, 50 por defecto) y `LIMITE_RPS` (20 por defecto).

## Pruebas

```powershell
python -m pytest -q app\src\04-Banco
```

El 18/12 pasaron 95 pruebas en Windows, incluidas 32 del panel. La de exclusión entre procesos requiere `fcntl` de Linux. La CI ejecuta las pruebas del repositorio en Linux.

Para repetir [el ensayo S10](evidencias/S10-concurrente.txt), ejecuta `python app/src/04-Banco/ensayo_s10.py` en un equipo de pruebas con Python 3.11 o posterior, Docker Compose v2 y las imágenes locales `ciudad-banco:v1` y `nginx:1.27-alpine`. El script crea una red interna y una base vacía, sin puertos publicados, y retira el proyecto al terminar.

Comprobador del contrato contra un banco en marcha, con el límite subido como en la CI (con 20 por segundo, alguna comprobación recibe 429):

```powershell
$env:LIMITE_RPS="1000"; python -m app.src.04-Banco.local
```

Con Identidad y el Banco en marcha, abre otra terminal.

```powershell
python app\src\04-Banco\comprobar_contrato.py http://127.0.0.1:8000 http://127.0.0.1:9000
```

## Despliegue inicial en un entorno aislado

Estas órdenes son para una instalación nueva. En la pareja ya coordinada, el arranque y la devolución los gestiona el supervisor. Lanzar Compose por separado podría sustituir el control de escritura.

```bash
docker compose -f compose.yaml -f app/src/04-Banco/compose.banco.yaml up -d --build
docker compose ps
```

Compose despliega dos réplicas tras nginx con una sola base SQLite. En producción el coordinador comprueba el permiso de escritura antes de reabrir el servicio. No se debe iniciar la otra copia por separado.

El 17/12 ensayamos la parada del Banco en EVO, el arranque automático en otra vivienda y la vuelta a EVO. El nombre público se conserva. El respaldo aloja la entrada y decide qué equipo puede escribir. Si se pierde ese equipo también se pierde la entrada pública. La [decisión CAP](EVIDENCIAS.md#decisión-cap-y-copia-de-seguridad) detalla las pausas y el riesgo de perder operaciones posteriores a la última copia.

El servidor toma las URL de la ciudad del fichero de configuración del despliegue. El fichero de entorno, los datos, las claves SSH y los datos de acceso a los servidores quedan fuera de Git.
