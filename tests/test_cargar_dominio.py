"""app/dominio.py carga el dominio que indica DOMINIO_CARPETA (issue #5).

Cada caso se importa en un proceso aparte: el dominio se carga una sola vez por proceso al importar."""
import os
import subprocess
import sys
import pathlib

RAIZ = pathlib.Path(__file__).parents[1]


def importar_dominio(carpeta: str) -> subprocess.CompletedProcess:
    entorno = os.environ | {"DOMINIO_CARPETA": carpeta, "PAGADOR_HILO": "0"}
    return subprocess.run([sys.executable, "-c", "from app import dominio; print(dominio.DEPENDENCIAS)"],
                          cwd=RAIZ, env=entorno, capture_output=True, text=True, timeout=60)


def test_sin_carpeta_carga_el_ejemplo():
    r = importar_dominio("")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "['identidad', 'notificaciones']"


def test_carpeta_de_equipo_con_imports_relativos():
    r = importar_dominio("10-Aseguradore-de-salud")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "['pagos', 'identidad']"


def test_carpeta_de_equipo_sin_init():
    r = importar_dominio("01-Identidad-digital")
    assert r.returncode == 0, r.stderr


def test_carpeta_inexistente_falla_con_mensaje_claro():
    r = importar_dominio("99-no-existe")
    assert r.returncode != 0
    assert "no existe la carpeta app/src/99-no-existe/" in r.stderr


def test_carpeta_fuera_de_src_falla():
    r = importar_dominio("../comun")
    assert r.returncode != 0
    assert "no existe la carpeta" in r.stderr


def test_carpeta_sin_dominio_falla_con_mensaje_claro():
    r = importar_dominio("02-Notificaciones")
    assert r.returncode != 0
    assert "falta app/src/02-Notificaciones/dominio.py" in r.stderr
