# Reparto de tareas · Hospital (P06, carpeta 08)

## Quién hace qué

| | Andrea | Kevin |
|---|---|---|
| Archivo | `ingresos.py` | `pacientes.py` |
| Endpoints | `POST /v1/ingresos`, `POST /v1/ingresos/{id}/alta`, `GET /v1/camas` | `POST /v1/pacientes`, `GET /v1/pacientes/{id}/historia` |
| Además | Cobertura con la aseguradora, modo degradado, caché de camas, eventos `ingreso.creado` y `alta.medica` | Permisos de la historia, evento `incidente.asignado`, aviso a Notificaciones |
| Pruebas | `tests/test_e08_ingresos.py` | `tests/test_e08_pacientes.py` |

Nadie edita el archivo del otro.

## Lo único que compartimos

- Kevin ofrece `pacientes.obtener(c, id)`, que devuelve el paciente o `None`.
- Andrea ofrece `ingresos.de_paciente(c, id)`, que devuelve la lista de ingresos.

Si hay que cambiar una de las dos, se acuerda antes.

## Orden de trabajo

1. Una PR con el esqueleto: `__init__.py`, `dominio.py` y las dos funciones vacías.
2. Cuando esté fusionada, cada uno trabaja en su archivo.

## Reglas

- Cada uno programa en su propia copia del repo. El servidor solo se usa para desplegar lo ya fusionado.
- Una tarea, una rama `e08/...` y una PR. La revisa el otro.
- No se tocan los archivos comunes ni las carpetas de otros equipos.
