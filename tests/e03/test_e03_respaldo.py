"""E03 · G6: copia de seguridad y restauración (S9). RESPONSABLE: Gonzalo.

Sin Docker: bases SQLite en carpetas temporales, así que corre en CI.
"""
import contextlib
import importlib
import os
import sqlite3
import threading

import pytest

respaldo = importlib.import_module("app.src.03-Pasarela-de-pagos.ops.respaldo")


def abrir(ruta):
    c = sqlite3.connect(ruta, timeout=10, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")     # como app/comun/db.py
    return contextlib.closing(c)


def base(ruta, filas=10):
    with abrir(ruta) as c:
        c.execute("CREATE TABLE pagos (id INTEGER PRIMARY KEY, importe_cent INTEGER)")
        c.executemany("INSERT INTO pagos (importe_cent) VALUES (?)", [(100,)] * filas)
    return str(ruta)


def contar(ruta):
    with contextlib.closing(sqlite3.connect(ruta)) as c:
        return c.execute("SELECT COUNT(*) FROM pagos").fetchone()[0]


def test_copia_coherente_mientras_se_escribe(tmp_path):
    """Una copia en caliente, con otro hilo escribiendo, está entera y es una foto de un momento dado."""
    origen = base(tmp_path / "servicio.db")
    parar = threading.Event()

    def escribir():
        with abrir(origen) as c:
            while not parar.is_set():
                c.execute("INSERT INTO pagos (importe_cent) VALUES (100)")

    hilo = threading.Thread(target=escribir)
    hilo.start()
    try:
        antes = contar(origen)
        copia = respaldo.copiar(origen, tmp_path / "copias")
        despues = contar(origen)
    finally:
        parar.set()
        hilo.join()

    respaldo.verificar(copia)
    assert antes <= contar(copia) <= despues
    assert not os.path.exists(copia + "-wal"), "la copia debe quedar en un solo fichero"


def test_conserva_las_ultimas_n(tmp_path):
    origen = base(tmp_path / "servicio.db")
    hechas = [respaldo.copiar(origen, tmp_path / "copias", guardar=3) for _ in range(5)]
    assert sorted(os.listdir(tmp_path / "copias")) == [os.path.basename(c) for c in hechas[-3:]]


def test_restaurar_vuelve_a_la_copia_y_guarda_la_anterior(tmp_path):
    origen = base(tmp_path / "servicio.db", filas=10)
    copia = respaldo.copiar(origen, tmp_path / "copias")
    with abrir(origen) as c:
        c.execute("INSERT INTO pagos (importe_cent) VALUES (100)")   # llega después de la copia

    respaldo.restaurar(copia, origen)

    assert contar(origen) == 10
    [anterior] = tmp_path.glob("servicio.db.antes-*[0-9]")      # sin sus -wal / -shm
    assert contar(anterior) == 11, "restaurar no debe perder la base que había"


def test_restaurar_tras_perder_la_base(tmp_path):
    origen = base(tmp_path / "servicio.db", filas=7)
    copia = respaldo.copiar(origen, tmp_path / "copias")
    for sufijo in ("", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(origen + sufijo)
    respaldo.restaurar(copia, origen)
    assert contar(origen) == 7


def test_restaurar_que_falla_a_medias_no_toca_la_base(tmp_path, monkeypatch):
    """Disco lleno a mitad del volcado: la base actual sigue en su sitio, sin .antes ni .parcial."""
    origen = base(tmp_path / "servicio.db", filas=10)
    copia = respaldo.copiar(origen, tmp_path / "copias")

    def volcar_a_medias(desde, hacia):
        with open(hacia, "wb") as f:
            f.write(b"medio fichero")
        raise OSError("disco lleno")

    monkeypatch.setattr(respaldo, "_volcar", volcar_a_medias)
    with pytest.raises(OSError):
        respaldo.restaurar(copia, origen)
    assert contar(origen) == 10
    assert not list(tmp_path.glob("servicio.db.antes-*")) and not list(tmp_path.glob("*.parcial"))


def test_copiar_sin_base_no_la_crea(tmp_path):
    with pytest.raises(FileNotFoundError):
        respaldo.copiar(str(tmp_path / "no-existe.db"), tmp_path / "copias")
    assert not (tmp_path / "no-existe.db").exists()


def test_no_restaura_una_copia_ajena(tmp_path):
    ajena = tmp_path / "otra.db"
    with contextlib.closing(sqlite3.connect(ajena)) as c:
        c.execute("CREATE TABLE declaraciones (id INTEGER)")
    origen = base(tmp_path / "servicio.db")
    with pytest.raises(ValueError):
        respaldo.restaurar(str(ajena), origen)
    assert contar(origen) == 10, "una copia no válida no toca la base"
