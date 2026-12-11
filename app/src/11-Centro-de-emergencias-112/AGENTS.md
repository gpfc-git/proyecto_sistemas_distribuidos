# Equipo 12 · P08 Centro de Emergencias 112

Servicio de la PE3 Ciudad crítica de Sistemas Distribuidos, UDIT.

## Alcance y flujo de trabajo

- La rama de Jorge Tort es `e12/jorge-backend`. Antes de editar, comprueba `git status`, la rama activa y la sincronización con `origin/main`. Detente e informa si aparecen cambios inesperados.
- Crea o modifica archivos solo en `app/src/11-Centro-de-emergencias-112/` y en los archivos propios `tests/test_e11_*.py`, como establece `CONTRIBUTING.md`. Mantén fuera de los cambios la raíz, `app/main.py`, `app/dominio.py`, `app/comun/`, los contratos y las carpetas de otros equipos.
- Realiza commits, pushes, fusiones y aperturas de PR cuando Jorge las autorice para la entrega correspondiente. El cargador se incorpora desde `origin/main`.
- Usa datos sintéticos, tokens de prueba, una base temporal y dependencias simuladas. Quedan fuera del trabajo los secretos, los datos reales y las pruebas contra servicios de otros equipos.
- Consulta `README.md`, `docs/fichas/P08_emergencias.md`, `docs/contratos/P08_emergencias.openapi.yaml` y los módulos comunes de autenticación, idempotencia, SQLite, cliente y eventos. Las rutas, los métodos y los campos obligatorios del contrato son fijos.

## Reparto

- **Jorge Tort** desarrolla el backend de incidentes, con sus modelos, validación, persistencia, alta, consulta, priorización y contadores de integridad del dominio.
- **Miguel Tort** desarrolla las integraciones externas, el worker de asignación, el panel, la observabilidad y el despliegue. Consulta `INTERFACES.md` para coordinar los puntos de integración.

## Dominio y contrato

- El cargador registra esta carpeta como paquete `equipo` y carga `equipo.dominio`. Usa imports relativos entre módulos del equipo. Exporta `ESQUEMA`, `DEPENDENCIAS`, `router`, `auditoria` y `al_recibir_evento` desde `dominio.py`. Si el cargador sigue fuera de `main`, consulta `git show 8ec60ce:app/dominio.py`.
- `POST /v1/incidentes` exige un token RS256 de Identidad, rol `ciudadano` o `servicio`, y `Idempotency-Key` de hasta 100 caracteres. El cuerpo exige `ubicacion` y `descripcion` de 1 a 200 caracteres y `gravedad` entera entre 1 y 5. Rechaza propiedades extra. Usa la idempotencia común para guardar el incidente y la respuesta en la misma transacción. La misma petición se reproduce y el cambio de cuerpo con la misma clave devuelve `409`. El alta devuelve `201` con `id` y `estado`.
- `GET /v1/incidentes/{id}` permite consultar el incidente a quien lo creó o a un inspector. Los estados son `recibido`, `asignado`, `en_camino` y `cerrado`. `GET /v1/panel` es exclusivo del inspector y muestra los incidentes abiertos por gravedad y el tiempo medio de asignación.
- Persiste en SQLite con los mecanismos comunes de WAL y `BEGIN IMMEDIATE`. Prioriza la gravedad en la cola y conserva el orden de llegada entre incidentes de la misma gravedad. Los de gravedad 5 deben quedar asignados o escalados en menos de 5 segundos.
- En modo degradado por caída de Hospital, conserva el incidente en `recibido` para reintentar. La ficha prevé `202` y el OpenAPI publica `201`. Esta fase usa `201` e `INTERFACES.md` documenta la decisión pendiente y el marcador local de escalado.
- `auditoria(c)` devuelve como mínimo `recibidos`, `asignados`, `pendientes` y `cerrados`. Debe cumplirse `recibidos = asignados + pendientes + cerrados`.
- Las dependencias son Hospital (P06) para consultar camas y asignar, Notificaciones (P02) para avisar con prioridad alta e Identidad (P01) para los tokens. Usa el cliente común para las llamadas. Publica `incidente.asignado` con el outbox común en la transacción del cambio correspondiente. El dominio carece de eventos de entrada.
- Reutiliza los endpoints comunes de salud, información, métricas, auditoría y eventos. La sonda y el balanceador consultan `/salud/listo`. Registra los hitos de entrega con sus pruebas y capturas en las evidencias del equipo.
- Mantén las transacciones de reserva y confirmación cortas. Ejecuta las llamadas a dependencias entre transacciones y entrega los eventos de asignación mediante el outbox común. Guarda las pruebas de pytest en `tests/test_e11_*.py` y los resultados reales en `EVIDENCIAS.md`. El script independiente `pruebas/medir_escalado.py` se mantiene en la carpeta del P08.
