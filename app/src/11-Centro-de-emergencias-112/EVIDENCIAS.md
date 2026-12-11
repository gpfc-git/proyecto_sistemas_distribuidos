# Evidencias · Equipo 12 · P08 Centro de Emergencias 112

Verificación local del 11 de diciembre de 2026 en `e12/jorge-backend`. Las pruebas usaron Python 3.12, SQLite temporal, solicitudes en proceso, tokens RSA sintéticos y dependencias simuladas. El acceso saliente por socket se bloqueó durante las ejecuciones de pytest. Los hitos se registran como cambios de trabajo, con los resultados de esta verificación.

| Hito | Evidencia comprobada |
| --- | --- |
| Alta y consulta | `test_incidentes.py` comprueba creación persistente, tipos, límites, roles, acceso por propietario o inspector, `401`, `403`, `404`, idempotencia, `409` y concurrencia. |
| Alta transaccional | Un fallo en la escritura de idempotencia revierte al mismo tiempo el incidente y la entrada de cola. El reintento posterior crea el incidente. |
| Cola persistente | `test_cola.py` comprueba gravedad 5 antes de avisos leves, orden de antigüedad, reservas simultáneas sin duplicados, recuperación al vencer y rechazo de tokens de reserva obsoletos. La prueba de reinicio abre la misma SQLite desde procesos nuevos y verifica la demora y el número de intentos. |
| Auditoría e integridad | Las pruebas comprueban los cuatro estados, el acceso inspector y la clasificación de un incidente reservado, reprogramado y escalado como pendiente. |
| Confirmación y outbox | Con un evento sintético, la prueba persiste asignación y outbox juntos o revierte ambos si falla la escritura local. |
| Primitiva de escalado | Con Hospital simulado y reloj controlado, la prueba admite nuevas emergencias mientras el intento sigue en curso, marca el crítico dentro de la ventana simulada y conserva el reintento. Esto verifica la lógica local. El plazo en despliegue queda pendiente de medición. |
| Compatibilidad del cargador | Se ejecutó en memoria el `app/dominio.py` de `8ec60ce` y cargó `equipo.dominio` con las cinco exportaciones requeridas. El arnés de pruebas monta la API común con P08 antes de que el cargador llegue a `main`. |

## Reproducir

Desde la raíz, en un entorno con las dependencias de `requirements.txt` instaladas y configuración de pruebas local, ejecuta las suites que correspondan.

```bash
python3 -B -m pytest -q -p no:cacheprovider tests app/src/11-Centro-de-emergencias-112/pruebas
python3 -B -m pytest -q -p no:cacheprovider tests/test_contrato.py
python3 -B -m pytest -q -p no:cacheprovider app/src/11-Centro-de-emergencias-112/pruebas
```

| Ejecución | Superadas | Fallidas |
| --- | ---: | ---: |
| Suite completa de `tests/` y P08 | 71 | 0 |
| Contrato común, incluido en la suite completa | 8 | 0 |
| P08, incluido en la suite completa | 37 | 0 |

Cada ejecución emitió un aviso de deprecación de Starlette por el uso de `httpx` en `TestClient`. La integración externa, la decisión sobre `202` y el significado operativo del escalado quedan pendientes en [INTERFACES.md](INTERFACES.md).

## Auditoría posterior

| Ejecución tras las correcciones | Superadas | Fallidas |
| --- | ---: | ---: |
| Rama local, suite completa | 78 | 0 |
| Rama local, P08 | 44 | 0 |
| Copia temporal de `origin/main` (`cc3e97f`) con P08, sin fusionar | 99 | 0 |

Las dos primeras ejecuciones usan los mismos comandos de la sección anterior. La nueva prueba de dos réplicas levanta dos procesos con la aplicación ASGI, firma RSA de prueba y una SQLite compartida. Los dos reciben el mismo ID, uno reproduce la respuesta y solo uno obtiene la reserva. Las pruebas nuevas verifican la documentación OpenAPI de incidentes, el desafío Bearer, errores sin reflejo de datos, el límite de cuerpo sin `Content-Length` y el `503` bajo contención real.

Los cargadores de `8ec60ce` y del nuevo `origin/main` reexportaron los cinco elementos. Una verificación de contención real confirmó que una escritura que se solapa con el vencimiento puede retrasar el escalado local más de cinco segundos. El incidente y su marca quedaron persistidos. Se reprodujo también que el `POST /v1/eventos` común admite una entrada sin la `fecha` exigida por el contrato. Ese ajuste corresponde al código común.
