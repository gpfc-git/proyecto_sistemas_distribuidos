# Banco · Equipo 04 · Esqueleto de la fase 1

Objetivo del viernes 11 de diciembre: llegar al ensayo con el Banco desplegado y las primeras pruebas recogidas en [EVIDENCIAS.md](EVIDENCIAS.md).

El proyecto arranca en local y muestra las rutas del Banco en OpenAPI. Las operaciones de negocio devuelven 501. Cada `TODO` en [dominio.py](dominio.py) indica en qué sprint se implementa.

## Comprobar el arranque

Desde la raíz del repo, con las dependencias de `requirements.txt` instaladas, abre dos terminales.

```powershell
python -m uvicorn dev.identidad_falsa:app --host 127.0.0.1 --port 9000
```

```powershell
python -m app.src.04-Banco.local
```

Comprueba que el servicio está listo y que se identifica como `banco`, pareja `P04`. Puedes consultar las rutas en `http://127.0.0.1:8000/docs`.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/salud/listo
Invoke-RestMethod http://127.0.0.1:8000/info
```

La plantilla guarda su base local en `banco-local.db`. La tabla de cuentas se añade en el sprint 1.

```text
python -m pytest -q
```

## Sprints hasta el ensayo

El reparto entre Miguel y Carlos es una propuesta. Cada PR usa una rama `e04/...`, cubre solo la carpeta del Banco y sus pruebas, y la revisa el compañero.

| Sprint | Miguel | Carlos | Criterio de cierre |
|---|---|---|---|
| **1 · 8 dic · Cuentas** | Crear la tabla de cuentas e implementar el alta con saldo cero y la consulta por IBAN. Aplicar los permisos y la idempotencia de la plantilla. | Escribir las pruebas del alta, de la persistencia, del acceso de titular e inspector y de las peticiones repetidas. | El rol servicio crea una cuenta a cero. La misma clave con el mismo cuerpo devuelve el mismo IBAN y con otro cuerpo da 409. Solo el titular y el inspector pueden consultar la cuenta. |
| **2 · 9 dic · Dinero e integración** | Completar depósitos, transferencias, cargos y abonos con SQLite e idempotencia. Añadir movimientos y contadores al inspector. | Preparar en `tests/test_e04_movimientos.py` las pruebas de saldo, concurrencia y repetición. Acordar con Pagos y Hacienda el identificador de servicio, los datos de prueba y el evento `movimiento.registrado`. | Ningún saldo negativo. Todos los céntimos quedan contabilizados. Una misma petición mueve dinero una vez. Con Hacienda simulada fuera de servicio, el movimiento se registra y su evento queda pendiente para el reintento. |
| **3 · 10–11 dic · Despliegue y ensayo** | Ejecutar la conformidad del profesor cuando esté disponible y completar las primeras filas de evidencias. | Verificar dos réplicas, nginx, salud y métricas. Desplegar cuando llegue el acceso y comprobar una operación de prueba con datos sintéticos. | Las dos réplicas están sanas, el flujo básico funciona y el grupo llega al ensayo con pruebas y evidencias reproducibles. |

### Decisión del sprint 2

Confirmad con Pagos cómo se emparejan el cargo y el abono por `pago` y cómo se contabiliza el dinero entre ambos pasos. La prueba debe comprobar la conservación de céntimos también si el abono se retrasa. Acordad qué valor de `sub` identifica a Pagos antes de activar esas rutas.

### Arranque con Compose

Cread un `.env` local a partir de `.env.example`. El archivo de Compose del equipo carga el dominio del Banco en el servidor común.

```text
docker compose -f compose.yaml -f app/src/04-Banco/compose.banco.yaml --profile dev up -d --build
```

En la máquina de la ciudad, usad las credenciales de servicio y las direcciones que dé Julio. Si configuráis `CIUDAD_JSON`, montad el archivo dentro del contenedor con una configuración local. Guardad la IP, las credenciales, `ciudad.json` y `.env` fuera del repositorio. Antes del ensayo, registrad en las evidencias la salida de `docker compose ps` y la comprobación de `/salud/listo`.

Usad `fichas/P04_banco.md` y `contratos/P04_banco.openapi.yaml` de los ZIP oficiales de Blackboard.
