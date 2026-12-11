"""E10: el paquete de la Aseguradora carga y sus piezas encajan."""
import importlib
import importlib.util
import pathlib
import sqlite3
import sys

CARPETA = pathlib.Path(__file__).parents[1] / "app" / "src" / "10-Aseguradore-de-salud"

def cargar_e10():
    """La carpeta empieza por número y lleva guiones: se carga como paquete por ruta."""
    if "e10.dominio" in sys.modules:
        return sys.modules["e10.dominio"]
    spec = importlib.util.spec_from_file_location("e10", CARPETA / "__init__.py",
                                                  submodule_search_locations=[str(CARPETA)])
    paquete = importlib.util.module_from_spec(spec)
    sys.modules["e10"] = paquete
    spec.loader.exec_module(paquete)
    return importlib.import_module("e10.dominio")


def test_dominio_carga():
    d = cargar_e10()
    assert d.DEPENDENCIAS == ["pagos", "identidad"]
    assert "polizas" in d.ESQUEMA and "siniestros" in d.ESQUEMA


def test_auditoria_con_campos_de_la_ficha():
    d = cargar_e10()
    c = sqlite3.connect(":memory:")
    c.executescript(d.ESQUEMA)
    a = d.auditoria(c)
    assert {"polizas", "siniestros", "pagados_cent"} <= a.keys()