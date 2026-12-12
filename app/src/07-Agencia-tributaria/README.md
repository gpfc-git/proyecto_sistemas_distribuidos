# Agencia Tributaria · equipo e07 · ficha P05

[![CI e07](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml/badge.svg?branch=e07/main)](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/actions/workflows/ci.yml?query=branch%3Ae07%2Fmain)

La insignia mira solo la rama `e07/main`: verde significa que su último push pasa `pytest` y `docker build`.

| Dónde | Qué hay |
|---|---|
| [`INTERFAZ.md`](INTERFAZ.md) | Cómo encajan la API, la cola, el cobro y los eventos |
| [`EVIDENCIAS.md`](EVIDENCIAS.md) | Un hito por fila: commit, prueba y captura |
| [`operacion/`](operacion/README.md) | Compose y nginx de nuestra máquina, panel, prueba de carga y guía de guardias |
| `tests/test_e07_*.py` (en la raíz) | Nuestras pruebas |

El servicio se carga con `DOMINIO_CARPETA=07-Agencia-tributaria` en el `.env` (el `.env` no se sube a Git).
