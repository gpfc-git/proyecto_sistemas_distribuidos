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


def base(ruta, filas=10, desde=1):
    with abrir(ruta) as c:
        c.execute("CREATE TABLE pagos (id INTEGER PRIMARY KEY, importe_cent INTEGER)")
        c.executemany("INSERT INTO pagos VALUES (?, 100)", [(i,) for i in range(desde, desde + filas)])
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


def test_base_perdida_no_pisa_las_copias_buenas(tmp_path):
    """Se pierde la base, api crea una vacía y entran más pagos de los que había: ni se copia ni se borra nada."""
    origen, copias = base(tmp_path / "servicio.db", filas=10), tmp_path / "copias"
    buena = respaldo.copiar(origen, copias, guardar=1)
    for filas in (0, 10, 25):                       # menos, los mismos y más pagos que antes, todos nuevos
        for f in tmp_path.glob("servicio.db*"):
            f.unlink()
        base(origen, filas=filas, desde=1000)
        with pytest.raises(ValueError, match="faltan 10 pagos"):
            respaldo.copiar(origen, copias, guardar=1)
        assert [str(f) for f in copias.iterdir()] == [buena]

    respaldo.restaurar(respaldo.ultima(copias), origen)
    assert contar(origen) == 10
    respaldo.copiar(origen, copias)                 # y tras restaurar vuelve a haber copias


def test_una_copia_dañada_no_impide_las_siguientes(tmp_path):
    origen, copias = base(tmp_path / "servicio.db"), tmp_path / "copias"
    respaldo.copiar(origen, copias)
    with open(respaldo.copiar(origen, copias), "wb") as f:
        f.write(b"basura" * 1000)
    respaldo.copiar(origen, copias)
    with abrir(origen) as c:
        c.execute("DELETE FROM pagos")
    with open(respaldo.ultima(copias), "wb") as f:
        f.write(b"basura" * 1000)
    assert respaldo.perdidos(origen, copias) == 10, "con la última dañada se compara con la anterior"


def test_restaurar_una_copia_antigua_no_para_las_copias(tmp_path):
    origen, copias = base(tmp_path / "servicio.db", filas=10), tmp_path / "copias"
    antigua = respaldo.copiar(origen, copias)
    with abrir(origen) as c:
        c.execute("INSERT INTO pagos (importe_cent) VALUES (100)")
    nueva = respaldo.copiar(origen, copias)

    respaldo.restaurar(antigua, origen)
    assert respaldo.apartar(origen, copias) == [nueva + ".apartada"]
    assert contar(nueva + ".apartada") == 11, "apartar no borra"
    respaldo.copiar(origen, copias)
    assert contar(respaldo.ultima(copias)) == 10


def test_restaurar_una_ruta_que_no_existe_no_crea_nada(tmp_path):
    """Una ruta mal escrita, o una copia ya rotada, no puede dejar una copia vacía entre las buenas."""
    origen, copias = base(tmp_path / "servicio.db", filas=10), tmp_path / "copias"
    buena = respaldo.copiar(origen, copias)
    with pytest.raises(sqlite3.OperationalError):
        respaldo.restaurar(str(copias / "pagos-99999999.db"), origen)
    assert respaldo.ultima(copias) == buena and contar(origen) == 10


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
