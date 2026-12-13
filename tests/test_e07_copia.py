"""E07: copia de seguridad y restauración del SQLite (S9). (Lucas)

Sin red ni FastAPI: se carga copia_seguridad.py y esquema.py por ruta y se trabaja con ficheros temporales."""
import contextlib
import importlib.util
import pathlib
import sqlite3

import pytest

CARPETA = pathlib.Path(__file__).parents[1] / "app" / "src" / "07-Agencia-tributaria"


def _cargar(nombre):
    spec = importlib.util.spec_from_file_location(f"e07_{nombre}_aislado", CARPETA / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


copia = _cargar("copia_seguridad")
ESQUEMA = _cargar("esquema").ESQUEMA


@pytest.fixture
def base(tmp_path):
    """Una base de datos como la del servicio (WAL) con 50 declaraciones y 10 movimientos."""
    ruta = tmp_path / "servicio.db"
    c = sqlite3.connect(ruta, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(ESQUEMA)
    for i in range(50):
        c.execute("INSERT INTO declaraciones (id, contribuyente, ejercicio, ingresos_cent, iban) VALUES (?,?,?,?,?)",
                  (f"d{i}", f"ana{i}", 2025, 1_000_000 + i, f"ES-{i}"))
    for i in range(10):
        c.execute("INSERT INTO movimientos (evento_id, iban, titular, importe_cent) VALUES (?,?,?,?)",
                  (f"ev{i}", f"ES-{i}", f"ana{i}", 500))
    yield ruta, c
    c.close()


def suma_ingresos(ruta):
    with contextlib.closing(sqlite3.connect(ruta)) as c:
        return c.execute("SELECT SUM(ingresos_cent) FROM declaraciones").fetchone()[0]


def test_copia_tiene_lo_mismo_que_el_original(base, tmp_path):
    ruta, _ = base
    hecha = copia.copiar(ruta, tmp_path / "copias")
    assert hecha.is_file() and hecha.name.startswith("hacienda-")
    assert copia.verificar(hecha)["declaraciones"] == 50
    assert copia.contar(hecha) == copia.contar(ruta)
    assert suma_ingresos(hecha) == suma_ingresos(ruta)
    assert not pathlib.Path(str(hecha) + "-wal").exists()            # un solo fichero


def test_restaurar_tras_perder_datos(base, tmp_path):
    ruta, c = base
    antes = copia.contar(ruta)
    hecha = copia.copiar(ruta, tmp_path / "copias")
    c.execute("DELETE FROM declaraciones")                           # el desastre
    c.close()
    assert copia.contar(ruta)["declaraciones"] == 0

    copia.restaurar(hecha, ruta, forzar=True)
    assert copia.contar(ruta) == antes
    assert suma_ingresos(ruta) == 1_000_000 * 50 + sum(range(50))


def test_copia_en_caliente_no_incluye_lo_que_esta_a_medias(base, tmp_path):
    ruta, c = base
    c.execute("BEGIN IMMEDIATE")                                     # una réplica escribiendo ahora mismo
    c.execute("INSERT INTO declaraciones (id, contribuyente, ejercicio, ingresos_cent, iban)"
              " VALUES ('a_medias','x',2025,1,'x')")
    hecha = copia.copiar(ruta, tmp_path / "copias")
    c.execute("ROLLBACK")
    assert copia.verificar(hecha)["declaraciones"] == 50             # coherente: sin la fila sin confirmar


def test_no_restaura_encima_sin_forzar(base, tmp_path):
    ruta, _ = base
    hecha = copia.copiar(ruta, tmp_path / "copias")
    with pytest.raises(SystemExit):
        copia.restaurar(hecha, ruta)


def test_rechaza_copias_rotas_o_ajenas(tmp_path):
    rota = tmp_path / "rota.db"
    rota.write_bytes(b"esto no es una base de datos" * 100)
    with pytest.raises((SystemExit, sqlite3.DatabaseError)):
        copia.verificar(rota)
    ajena = tmp_path / "ajena.db"
    with contextlib.closing(sqlite3.connect(ajena)) as c:
        c.execute("CREATE TABLE otra (x)")
        c.commit()
    with pytest.raises(SystemExit):
        copia.verificar(ajena)


def test_solo_guarda_las_ultimas(base, tmp_path):
    ruta, _ = base
    for _ in range(5):
        copia.copiar(ruta, tmp_path / "copias", guardar=3)
    assert len(list((tmp_path / "copias").glob("hacienda-*.db"))) == 3


def test_linea_de_ordenes(base, tmp_path, capsys):
    ruta, _ = base
    copia.main(["copiar", "--db", str(ruta), "--dir", str(tmp_path / "copias")])
    hecha = next((tmp_path / "copias").glob("hacienda-*.db"))
    copia.main(["verificar", str(hecha)])
    destino = tmp_path / "restaurada.db"
    copia.main(["restaurar", str(hecha), "--db", str(destino)])
    assert copia.contar(destino) == copia.contar(ruta)
    assert "copia hecha" in capsys.readouterr().out


def test_copia_fallida_no_deja_parcial(base, tmp_path, monkeypatch):
    ruta, _ = base

    def rota(_ruta):
        raise SystemExit("copia dañada")

    monkeypatch.setattr(copia, "verificar", rota)
    with pytest.raises(SystemExit):
        copia.copiar(ruta, tmp_path / "copias")
    assert list((tmp_path / "copias").iterdir()) == []            # ni .parcial ni copia a medias


def test_restaurar_guarda_la_base_que_habia(base, tmp_path):
    ruta, c = base
    hecha = copia.copiar(ruta, tmp_path / "copias")              # copia con 50
    c.execute("INSERT INTO declaraciones (id, contribuyente, ejercicio, ingresos_cent, iban)"
              " VALUES ('d50','ana50',2025,1,'ES-50')")             # luego llega una más (51)
    c.close()

    copia.restaurar(hecha, ruta, forzar=True)
    assert copia.contar(ruta)["declaraciones"] == 50
    antes = list(tmp_path.glob("servicio.db.antes-*"))
    assert len(antes) == 1
    assert copia.contar(antes[0])["declaraciones"] == 51          # se puede deshacer: nada se ha perdido


@pytest.mark.parametrize("romper", [
    lambda ruta: ruta.write_bytes(b"esto no es una base de datos" * 500),      # basura
    lambda ruta: ruta.write_bytes(ruta.read_bytes()[:5000]),                    # truncada
])
def test_restaurar_encima_de_una_base_danada(base, tmp_path, romper):
    """Es el caso para el que existe la copia: la base de la máquina ya no se puede abrir. (Rodrigo)"""
    ruta, c = base
    hecha = copia.copiar(ruta, tmp_path / "copias")
    c.close()
    romper(ruta)

    copia.restaurar(hecha, ruta, forzar=True)
    assert copia.contar(ruta)["declaraciones"] == 50
    assert len(list(tmp_path.glob("servicio.db.antes-*"))) >= 1  # la dañada se aparta, no se borra
    assert not list(tmp_path.glob("*.restaurando"))
