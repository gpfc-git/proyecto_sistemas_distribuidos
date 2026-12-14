"""S9: copia periódica de la base de datos SQLite a un segundo volumen. RESPONSABLE: Gonzalo.

La decisión (CP, por qué una copia de seguridad y no una réplica) y el procedimiento están en DESIGN.md, D8.

Corre como contenedor propio en compose.pagos.yaml (no dentro de los procesos de la API,
o todos los workers copiarían a la vez):
    python -m app.src.03-Pasarela-de-pagos.ops.respaldo                     bucle: una copia cada RESPALDO_SEGUNDOS
    python -m app.src.03-Pasarela-de-pagos.ops.respaldo restaurar [copia]   con api y respaldo PARADOS; por defecto la última

Por qué Connection.backup() y no cp: la base está en modo WAL y las dos réplicas escriben a la vez; cp puede dejar
fuera lo que está en servicio.db-wal o copiar una página a medias. backup() copia lo confirmado, nada a medias.
"""
import contextlib
import datetime
import logging
import os
import pathlib
import sqlite3
import sys
import time

from app import config

DIRECTORIO = os.environ.get("RESPALDO_DIR", "/home/app")
SEGUNDOS = float(os.environ.get("RESPALDO_SEGUNDOS", "300"))
# 24 x 5 min = 2 h. Cada copia es la base entera y va al mismo disco que ella: 288 (24 h) podían llenarlo.
GUARDAR = int(os.environ.get("RESPALDO_GUARDAR", "24"))

log = logging.getLogger("respaldo")


def _sello() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S-%f")


def _volcar(origen, destino) -> None:
    """Copia coherente de origen en destino, en un solo fichero (sin -wal)."""
    with contextlib.closing(sqlite3.connect(origen, timeout=30)) as o, \
         contextlib.closing(sqlite3.connect(destino)) as d:
        o.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")


def verificar(copia) -> None:
    """La copia se abre, pasa integrity_check y es nuestra (tiene la tabla pagos)."""
    uri = pathlib.Path(copia).resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as c:
        estado = c.execute("PRAGMA integrity_check").fetchone()[0]
        nuestra = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pagos'").fetchone()
    if estado != "ok" or not nuestra:
        raise ValueError(f"copia no válida ({copia}): {estado}, tabla pagos: {bool(nuestra)}")


def copiar(origen: str, destino_dir: str, guardar: int = GUARDAR) -> str:
    """Copia consistente con sqlite3.Connection.backup(), nombrada por marca de tiempo. Devuelve su ruta.
    Solo las copias verificadas llevan el nombre final; se conservan las `guardar` más nuevas."""
    if not os.path.exists(origen):        # sqlite3.connect crearía una base vacía en su lugar
        raise FileNotFoundError(origen)
    carpeta = pathlib.Path(destino_dir)
    carpeta.mkdir(parents=True, exist_ok=True)
    final = carpeta / f"pagos-{_sello()}.db"
    parcial = final.with_suffix(".db.parcial")
    try:
        _volcar(origen, parcial)
        verificar(parcial)
        parcial.rename(final)
    finally:
        parcial.unlink(missing_ok=True)
    for vieja in sorted(carpeta.glob("pagos-*.db"))[:-guardar]:
        vieja.unlink()
    return str(final)


def restaurar(copia: str, destino: str) -> None:
    """Qué hacemos si se pierde la base de datos (DESIGN.md, D8): con api y respaldo parados, volcar la copia a un
    fichero aparte y verificarlo; solo entonces guardar la base actual como destino.antes-<sello> (con su -wal
    y -shm, así sigue abriéndose) y poner la copia en su lugar. Si algo falla antes, la base actual no se toca."""
    parcial = destino + ".parcial"
    try:
        _volcar(copia, parcial)
        verificar(parcial)
        antes = f"{destino}.antes-{_sello()}"
        for sufijo in ("", "-wal", "-shm"):
            if os.path.exists(destino + sufijo):
                os.rename(destino + sufijo, antes + sufijo)
        os.rename(parcial, destino)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(parcial)


def ultima(destino_dir: str = DIRECTORIO) -> str:
    copias = sorted(pathlib.Path(destino_dir).glob("pagos-*.db"))
    if not copias:
        raise SystemExit(f"no hay copias en {destino_dir}")
    return str(copias[-1])


def bucle() -> None:
    while True:
        try:
            log.info("respaldo: %s", copiar(config.DB_RUTA, DIRECTORIO))
        except Exception as error:        # nunca morir: sin base aún (primer arranque), disco lleno...
            log.warning("respaldo: %s", error)
        time.sleep(SEGUNDOS)


if __name__ == "__main__":
    from app.comun import registro
    registro.configurar()
    if sys.argv[1:2] == ["restaurar"]:
        copia = sys.argv[2] if len(sys.argv) > 2 else ultima()
        restaurar(copia, config.DB_RUTA)
        print(f"restaurada {copia} en {config.DB_RUTA}")
    else:
        bucle()
