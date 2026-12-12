# Equipo 12 · P08 Centro de Emergencias 112

Servicio de la PE3 Ciudad crítica de Sistemas Distribuidos, UDIT.

## Alcance y flujo de trabajo

- La rama individual de Jorge Tort es `e12/jorge-backend`. La revisión de la PR #27 se hace en `e12/integracion-final`. Antes de editar, comprueba `git status`, la rama activa y la sincronización con `origin/main`. Detente e informa si aparecen cambios inesperados.
- Crea o modifica archivos solo en `app/src/11-Centro-de-emergencias-112/` y en los archivos propios `tests/test_e11_*.py`, como establece `CONTRIBUTING.md`. Mantén fuera de los cambios la raíz, `app/main.py`, `app/dominio.py`, `app/comun/`, los contratos y las carpetas de otros equipos.
- Realiza commits, pushes, fusiones y aperturas de PR cuando Jorge las autorice para la entrega correspondiente. El cargador se incorpora desde `origin/main`.
- Usa datos sintéticos, tokens de prueba, una base temporal y dependencias simuladas. Quedan fuera del trabajo los secretos, los datos reales y las pruebas contra servicios de otros equipos.
- Consulta el README del repositorio, `docs/fichas/P08_emergencias.md`, `docs/contratos/P08_emergencias.openapi.yaml` y los módulos comunes de autenticación, idempotencia, SQLite, cliente y eventos. Las rutas, los métodos y los campos obligatorios del contrato son fijos.

## Reparto

- **Jorge Tort** desarrolla el backend de incidentes, con sus modelos, validación, persistencia, alta, consulta, priorización y contadores de integridad del dominio.
- **Miguel Tort** desarrolla las integraciones externas, el worker de asignación, el panel, la observabilidad y el despliegue. Consulta `INTERFACES.md` para coordinar los puntos de integración.

## Dominio y contrato

- El cargador registra esta carpeta como paquete `equipo` y carga `equipo.dominio`. Usa imports relativos entre módulos del equipo. Exporta `ESQUEMA`, `DEPENDENCIAS`, `router`, `auditoria` y `al_recibir_evento` desde `dominio.py`. Si el cargador sigue fuera de `main`, consulta `git show 8ec60ce:app/dominio.py`.
- Respeta los roles, estados, límites de entrada y códigos HTTP del contrato. Usa idempotencia común en la misma transacción del alta. Mantén la autorización del propietario o inspector para la consulta y el rol inspector para el panel. Consulta [INTERFACES.md](INTERFACES.md) para el contrato interno y [EVIDENCIAS.md](EVIDENCIAS.md) para las verificaciones y los acuerdos abiertos.
- Usa WAL y transacciones SQLite cortas. Conserva la prioridad por gravedad y el orden de llegada entre incidentes de la misma gravedad. El objetivo para gravedad 5 es asignar o escalar antes de 5 s. El alta persiste en modo degradado; conserva el reintento y el invariante `recibidos = asignados + pendientes + cerrados`.
- Haz las llamadas externas entre transacciones y persiste `incidente.asignado` con el outbox común en la transacción que confirma el cambio. El dominio carece de eventos de entrada. Reutiliza los endpoints comunes de salud, información, métricas, auditoría y eventos. La sonda y el balanceador consultan `/salud/listo`.
- Guarda las pruebas de pytest en `tests/test_e11_*.py` y los resultados reales en [EVIDENCIAS.md](EVIDENCIAS.md). El script independiente `pruebas/medir_escalado.py` se mantiene en la carpeta del P08.
