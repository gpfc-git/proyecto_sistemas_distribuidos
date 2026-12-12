"""E08: el paquete del Hospital carga y sus piezas encajan."""
import importlib
import importlib.util
import pathlib
import sys

CARPETA = pathlib.Path(__file__).parents[1] / "app" / "src" / "08-Hospital"


def cargar_e08():
    """La carpeta empieza por número y lleva guiones: se carga como paquete por ruta."""
    if "e08.dominio" in sys.modules:
        return sys.modules["e08.dominio"]
    spec = importlib.util.spec_from_file_location("e08", CARPETA / "__init__.py",
                                                  submodule_search_locations=[str(CARPETA)])
    paquete = importlib.util.module_from_spec(spec)
    sys.modules["e08"] = paquete
    spec.loader.exec_module(paquete)
    return importlib.import_module("e08.dominio")


def test_dominio_carga():
    d = cargar_e08()
    assert d.DEPENDENCIAS == ["aseguradora", "identidad", "notificaciones"]
    assert callable(d.ingresos.de_paciente) and callable(d.pacientes.obtener)
