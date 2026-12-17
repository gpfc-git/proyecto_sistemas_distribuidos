# Aseguradora de salud · equipo 10 (P07)

Alejandro Blanco Rodríguez e Iván Herrera · PE3 Ciudad crítica · Sistemas Distribuidos

Este repositorio es el de toda la ciudad. **Nuestra parte es esta carpeta y los ficheros `tests/test_e10_*.py`.**
Lo común (`app/comun/`, `app/main.py`, `compose.yaml`, `nginx.conf`) es de la plantilla. Lo único que propusimos ahí, en PR aparte, fue el cupo propio de la salud en nginx (#39), para que un ataque desde una IP no nos haga parecer caídos.
Etiqueta de la entrega: **`e10-pe3-final`** (las etiquetas llevan el prefijo del equipo, ver `CONTRIBUTING.md` §7).

## Qué hace

- **Pólizas y cobertura.** El Hospital (P06) pregunta antes de cada ingreso si el paciente está cubierto y cuánto es el copago. Es lo crítico: tiene que contestar en menos de 300 ms aunque caiga cualquier otro servicio.
- **Siniestros.** Con el alta, el Hospital nos manda el importe del ingreso (`alta.medica` o `POST /v1/siniestros`). Un ingreso, un siniestro, aunque llegue dos veces.
- **Pago.** El siniestro se paga al Hospital a través de Pagos (P03), en segundo plano y una sola vez. Al terminar avisamos al Hospital con `siniestro.pagado` (outbox).

Dependencias: Identidad (P01) para los tokens, Pagos (P03) para pagar y el Banco (P04), donde está nuestra cuenta.

## Dónde está cada cosa

| Fichero | Qué hace | Hitos |
|---|---|---|
| `dominio.py` | Une las piezas: rutas, esquema de la base y hilos de fondo | — |
| `polizas.py` | Alta de pólizas, planes y copago, cobertura con caché de 5 s | S3, S4 |
| `siniestros.py` | Alta de siniestros: `Idempotency-Key`, `UNIQUE(ingreso)` y `BEGIN IMMEDIATE` | S2, S5, S6, S7 |
| `eventos_entrada.py` | Eventos del Hospital (`alta.medica`), validados en la frontera | S8 |
| `pagador.py` | Pago en segundo plano: reintentos con espera creciente, clave `siniestro-<id>`, cortacircuitos y modo degradado, evento `siniestro.pagado` en el outbox | S2, S8, S10 |
| `seguridad.py` | Solo el Hospital crea siniestros, solo se paga a sus IBAN, topes de dinero y registro de seguridad | Seguridad |
| `alertas.py` | Vigilante que lanza alertas (pagos atascados, circuito abierto, 5xx, p99 > 300 ms) | R4 |
| `analitica.py` | Siniestralidad por plan para el inspector | S12 |
| `panel.py`, `api_docs.py`, `documentacion.py` | Panel público (`/`), documentación de la API (`/api`, `/docs`) | Defensa |
| `copia.sh` | Copia de seguridad del SQLite cada hora (cron), comprobada con `integrity_check` | S9 |
| `DATOS.md` | Dónde están los datos, decisión CAP y qué pasa si se pierde la base | S9 |
| `EVIDENCIAS.md` | **Los 10 hitos con su commit, su prueba y su captura**, la seguridad, la integración con la ciudad y el ensayo del 11 | Todos |

## Rutas

| Ruta | Quién | Para qué |
|---|---|---|
| `POST /v1/polizas` | servicio | Dar de alta una póliza |
| `GET /v1/polizas/{id}/cobertura` | Hospital | ¿Está cubierto? Cobertura y copago antes de ingresar |
| `POST /v1/siniestros` | Hospital | Abrir el siniestro de un ingreso |
| `GET /v1/siniestros/{id}` | Hospital, titular o inspector | Estado del siniestro |
| `POST /v1/eventos` (común) | Hospital | `alta.medica` crea el siniestro |
| `GET /v1/analitica/siniestralidad` | inspector | Siniestralidad por plan |
| `GET /v1/alertas`, `GET /v1/seguridad/eventos` | inspector | Alertas y registro de seguridad |
| `GET /`, `GET /api` | público | Panel y documentación |

Más las comunes de la plantilla: `/salud/vivo`, `/salud/listo`, `/info`, `/metricas` y `/v1/auditoria`.

## Pruebas

```bash
python -m pytest -q tests/test_e10_*.py
```

14 ficheros, uno por pieza: idempotencia, concurrencia (20 hilos, un siniestro), eventos, pagador (Pagos caído, dos réplicas a la vez), copago, cobertura, blindaje, antifraude, alertas, analítica y panel. La CI las pasa en cada PR.

## Arrancar

Como el resto de la ciudad: `docker compose up -d --build` con `DOMINIO_CARPETA=10-Aseguradore-de-salud` en el `.env`. Las variables propias (`IBAN_ASEGURADORA`, `IBAN_HOSPITAL`, `HOSPITAL_SUB`, `URL_PAGOS`, `URL_HOSPITAL` y los topes de `seguridad.py`) se explican al principio de cada fichero.
