"""Cargador del dominio: elige qué código de equipo usa app/main.py (issue #5).

app/main.py hace `from app import dominio` y usa ESQUEMA, DEPENDENCIAS, router, auditoria y
al_recibir_evento. Este módulo no tiene lógica propia: carga el dominio elegido y reexporta esos nombres.

  · DOMINIO_CARPETA vacía o sin definir → el ejemplo de app/dominio_ejemplo.py (como hasta ahora).
  · DOMINIO_CARPETA=10-Aseguradore-de-salud → app/src/10-Aseguradore-de-salud/dominio.py.

Si la carpeta no existe o no tiene dominio.py, el servicio NO arranca: mejor fallar al principio
que servir el ejemplo sin que nadie se dé cuenta.
"""
import importlib
import importlib.machinery
import importlib.util
import os
import pathlib
import sys

CARPETA_EQUIPOS = pathlib.Path(__file__).parent / "src"

# Nombre con el que se registra la carpeta del equipo como paquete de Python. Ver _registrar_paquete.
PAQUETE_EQUIPO = "equipo"


def _registrar_paquete(carpeta: pathlib.Path) -> None:
    """Registra `carpeta` en sys.modules como el paquete `equipo`.

    Por qué hace falta: las carpetas se llaman como `10-Aseguradore-de-salud`, que no es un nombre
    válido de Python (empieza por número y lleva guiones), así que no se pueden importar con `import`.
    Creamos el paquete a mano a partir de su ruta y le damos un nombre válido, `equipo`.

    Por qué hay que meterlo en sys.modules: los imports relativos del equipo (`from . import polizas`)
    se resuelven buscando el paquete padre en sys.modules por su nombre. Si `equipo` no estuviera
    registrado ANTES de importar `equipo.dominio`, esos imports fallarían.

    El `__path__` del paquete apunta a la carpeta, así que `equipo.<módulo>` carga
    app/src/<carpeta>/<módulo>.py. Si la carpeta no tiene __init__.py, el paquete se crea vacío.
    """
    init = carpeta / "__init__.py"
    if init.is_file():
        spec = importlib.util.spec_from_file_location(PAQUETE_EQUIPO, init,
                                                      submodule_search_locations=[str(carpeta)])
    else:
        spec = importlib.machinery.ModuleSpec(PAQUETE_EQUIPO, None, is_package=True)
        spec.submodule_search_locations = [str(carpeta)]
    paquete = importlib.util.module_from_spec(spec)
    sys.modules[PAQUETE_EQUIPO] = paquete            # antes de ejecutarlo: su código puede importar submódulos
    if spec.loader:
        spec.loader.exec_module(paquete)


def _carpeta_del_equipo(nombre: str) -> pathlib.Path:
    """Ruta de app/src/<nombre>/, comprobando que existe y que tiene dominio.py."""
    carpeta = (CARPETA_EQUIPOS / nombre).resolve()
    if carpeta.parent != CARPETA_EQUIPOS.resolve() or not carpeta.is_dir():
        disponibles = ", ".join(sorted(c.name for c in CARPETA_EQUIPOS.iterdir() if c.is_dir()))
        raise RuntimeError(f"DOMINIO_CARPETA={nombre!r}: no existe la carpeta app/src/{nombre}/. "
                           f"Carpetas disponibles: {disponibles}")
    if not (carpeta / "dominio.py").is_file():
        raise RuntimeError(f"DOMINIO_CARPETA={nombre!r}: falta app/src/{nombre}/dominio.py")
    return carpeta


def _cargar():
    """Módulo de dominio elegido por DOMINIO_CARPETA (o el ejemplo si está vacía)."""
    nombre = os.environ.get("DOMINIO_CARPETA", "").strip()
    if not nombre:
        return importlib.import_module("app.dominio_ejemplo")
    _registrar_paquete(_carpeta_del_equipo(nombre))
    return importlib.import_module(f"{PAQUETE_EQUIPO}.dominio")


_dominio = _cargar()

# Lo que app/main.py usa del dominio.
ESQUEMA = _dominio.ESQUEMA
DEPENDENCIAS = _dominio.DEPENDENCIAS
router = _dominio.router
auditoria = _dominio.auditoria
al_recibir_evento = _dominio.al_recibir_evento
