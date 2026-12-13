"""Copia de seguridad del SQLite de Hacienda (S9). (Lucas)

Solo usa la biblioteca estándar: se puede lanzar en la máquina o dentro del contenedor sin instalar nada.

  Hacer una copia (en caliente, con el servicio funcionando):
      python app/src/07-Agencia-tributaria/copia_seguridad.py copiar --db /data/servicio.db --dir /data/copias

  Comprobar una copia:
      python app/src/07-Agencia-tributaria/copia_seguridad.py verificar /data/copias/hacienda-20261214-090000.db

  Restaurar (con el servicio PARADO: docker compose stop):
      python app/src/07-Agencia-tributaria/copia_seguridad.py restaurar /data/copias/hacienda-....db --db /data/servicio.db --forzar
  La base que había se guarda como /data/servicio.db.antes-<fecha>: para deshacer, se restaura esa.

Por qué la API de copia de sqlite3 y no copiar el fichero: la base de datos está en modo WAL y las dos
réplicas escriben a la vez. Copiar servicio.db con cp puede dejar fuera lo que aún está en servicio.db-wal
o pillar una página a medio escribir. Connection.backup() hace una copia coherente: lo confirmado hasta
ese momento, nada de lo que está a medias.
"""
import argparse
import contextlib
import datetime
import os
import pathlib
import sqlite3
import sys

TABLAS = ("declaraciones", "movimientos", "idempotencia", "outbox", "eventos_recibidos")
GUARDAR = int(os.environ.get("COPIAS_GUARDAR", "24"))      # cuántas copias se conservan


def _abrir(ruta, solo_lectura=False):
    """Conexión que SE CIERRA al salir del with. (El with de sqlite3 solo confirma, no cierra, y en
    Windows un fichero abierto no se puede renombrar ni sustituir.)"""
    if solo_lectura:
        uri = pathlib.Path(ruta).resolve().as_uri() + "?mode=ro"     # file:///C:/... también en Windows
        return contextlib.closing(sqlite3.connect(uri, uri=True))
    return contextlib.closing(sqlite3.connect(ruta, timeout=30))


def contar(ruta) -> dict:
    """Filas por tabla, para comparar original, copia y restauración."""
    with _abrir(ruta, solo_lectura=True) as c:
        existentes = {f[0] for f in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLAS if t in existentes}


def verificar(ruta) -> dict:
    """La copia se abre, pasa integrity_check y tiene las tablas de Hacienda. Devuelve las filas por tabla."""
    if not pathlib.Path(ruta).is_file():
        raise SystemExit(f"no existe {ruta}")
    with _abrir(ruta, solo_lectura=True) as c:
        estado = c.execute("PRAGMA integrity_check").fetchone()[0]
    if estado != "ok":
        raise SystemExit(f"copia dañada ({ruta}): {estado}")
    filas = contar(ruta)
    if "declaraciones" not in filas:
        raise SystemExit(f"{ruta} no tiene la tabla declaraciones: no es una base de datos de Hacienda")
    return filas


def _volcar(origen, destino):
    with _abrir(origen) as o, _abrir(destino) as d:
        o.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")    # la copia queda en un solo fichero, sin -wal


def copiar(db, carpeta, guardar=GUARDAR) -> pathlib.Path:
    carpeta = pathlib.Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    sello = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    final = carpeta / f"hacienda-{sello}.db"
    temporal = final.with_suffix(".db.parcial")
    try:
        _volcar(db, temporal)
        verificar(temporal)
        temporal.rename(final)                     # solo aparece con su nombre si está completa y verificada
    finally:
        temporal.unlink(missing_ok=True)           # si algo falla, no deja un .parcial que nadie borra
    for vieja in sorted(carpeta.glob("hacienda-*.db"))[:-guardar]:
        vieja.unlink()
    return final


def restaurar(copia, db, forzar=False) -> dict:
    filas = verificar(copia)
    db = pathlib.Path(db)
    if db.exists() and not forzar:
        raise SystemExit(f"{db} ya existe: para el servicio y repite con --forzar")
    temporal = db.with_name(db.name + ".restaurando")
    temporal.unlink(missing_ok=True)
    try:
        _volcar(copia, temporal)
        if db.exists():
            guardar_actual(db)                     # para poder deshacer una restauración equivocada
        for resto in (db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm")):
            resto.unlink(missing_ok=True)          # un -wal viejo se aplicaría encima de la copia
        os.replace(temporal, db)                   # de golpe: o la base vieja o la restaurada, nunca a medias
    finally:
        temporal.unlink(missing_ok=True)
    return filas


def guardar_actual(db) -> pathlib.Path:
    """Deja la base actual también como servicio.db.antes-<fecha>, antes de sustituirla.
    Primero vuelca su -wal dentro del fichero principal: si no, lo último confirmado se quedaría fuera.
    Es un enlace duro, no un cambio de nombre: servicio.db sigue existiendo hasta el os.replace de restaurar."""
    db = pathlib.Path(db)
    sello = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    antes = db.with_name(f"{db.name}.antes-{sello}")
    try:
        with _abrir(db) as c:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.DatabaseError:
        # base dañada (justo cuando hace falta restaurar): se aparta tal cual, con su -wal al lado
        wal = db.with_name(db.name + "-wal")
        if wal.exists():
            os.replace(wal, antes.with_name(antes.name + "-wal"))
    os.link(db, antes)
    return antes


def main(argv=None):
    p = argparse.ArgumentParser(description="Copia de seguridad del SQLite de Hacienda (S9)")
    sub = p.add_subparsers(dest="orden", required=True)
    c = sub.add_parser("copiar")
    c.add_argument("--db", default=os.environ.get("DB_RUTA", "/data/servicio.db"))
    c.add_argument("--dir", default=os.environ.get("COPIAS_DIR", "/data/copias"))
    c.add_argument("--guardar", type=int, default=GUARDAR)
    v = sub.add_parser("verificar")
    v.add_argument("copia")
    r = sub.add_parser("restaurar")
    r.add_argument("copia")
    r.add_argument("--db", default=os.environ.get("DB_RUTA", "/data/servicio.db"))
    r.add_argument("--forzar", action="store_true")
    a = p.parse_args(argv)

    if a.orden == "copiar":
        ruta = copiar(a.db, a.dir, a.guardar)
        print(f"copia hecha: {ruta} {contar(ruta)}")
    elif a.orden == "verificar":
        print(f"copia correcta: {verificar(a.copia)}")
    else:
        print(f"restaurada en {a.db}: {restaurar(a.copia, a.db, a.forzar)} (la anterior queda como {a.db}.antes-<fecha>)")


if __name__ == "__main__":
    sys.exit(main())
