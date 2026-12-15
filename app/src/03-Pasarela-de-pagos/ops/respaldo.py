"""S9: copia periódica de la base de datos SQLite a un segundo volumen. RESPONSABLE: Gonzalo.

La decisión (CP, por qué una copia de seguridad y no una réplica) y el procedimiento están en DESIGN.md, D8.

Corre como contenedor propio en compose.pagos.yaml (no dentro de los procesos de la API,
o todos los workers copiarían a la vez):
    python -m app.src.03-Pasarela-de-pagos.ops.respaldo                     bucle: una copia cada RESPALDO_SEGUNDOS
    python -m app.src.03-Pasarela-de-pagos.ops.respaldo restaurar [copia]   con api, respaldo y alerta PARADOS; por defecto la última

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


def _solo_leer(ruta) -> str:
    return pathlib.Path(ruta).resolve().as_uri() + "?mode=ro"      # ro: si el fichero no existe, falla en vez de crearlo


def _volcar(origen, destino) -> None:
    """Copia coherente de origen en destino, en un solo fichero (sin -wal)."""
    with contextlib.closing(sqlite3.connect(_solo_leer(origen), timeout=30, uri=True)) as o, \
         contextlib.closing(sqlite3.connect(destino)) as d:
        o.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")


def verificar(copia) -> None:
    """La copia se abre, pasa integrity_check y es nuestra (tiene la tabla pagos)."""
    with contextlib.closing(sqlite3.connect(_solo_leer(copia), uri=True)) as c:
        estado = c.execute("PRAGMA integrity_check").fetchone()[0]
        nuestra = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pagos'").fetchone()
    if estado != "ok" or not nuestra:
        raise ValueError(f"copia no válida ({copia}): {estado}, tabla pagos: {bool(nuestra)}")


def _faltan(copia, base) -> int:
    with contextlib.closing(sqlite3.connect(_solo_leer(copia), uri=True)) as c:
        c.execute("ATTACH ? AS actual", (_solo_leer(base),))
        return c.execute("SELECT COUNT(*) FROM main.pagos p WHERE NOT EXISTS"
                         " (SELECT 1 FROM actual.pagos a WHERE a.id = p.id)").fetchone()[0]


def perdidos(base, destino_dir) -> int:
    """Cuántos pagos de la última copia legible faltan en `base`. Nunca se borra ninguno: más de 0 es una base
    perdida, aunque se lea bien (api crea tablas vacías al arrancar) y ya tenga más pagos nuevos que los de antes."""
    for copia in sorted(pathlib.Path(destino_dir).glob("pagos-*.db"), reverse=True):
        with contextlib.suppress(sqlite3.DatabaseError):      # copia dañada: vale la anterior
            return _faltan(copia, base)
    return 0


def apartar(base, destino_dir) -> list[str]:
    """Tras restaurar a propósito una copia antigua: las que tienen pagos que `base` no tiene pasan a llamarse
    .apartada, sin borrarlas. Si no, `perdidos` daría la base por perdida y no habría más copias."""
    apartadas = []
    for copia in sorted(pathlib.Path(destino_dir).glob("pagos-*.db")):
        with contextlib.suppress(sqlite3.DatabaseError):
            if _faltan(copia, base):
                apartadas.append(str(copia.rename(copia.with_suffix(".db.apartada"))))
    return apartadas


def copiar(origen: str, destino_dir: str, guardar: int = GUARDAR) -> str:
    """Copia consistente con sqlite3.Connection.backup(), nombrada por marca de tiempo. Devuelve su ruta.
    Solo las copias verificadas llevan el nombre final; se conservan las `guardar` más nuevas.
    Una base perdida no se copia: sería la última copia, la que se restaura, y acabaría borrando las buenas."""
    if not os.path.exists(origen):        # sqlite3.connect crearía una base vacía en su lugar
        raise FileNotFoundError(origen)
    carpeta = pathlib.Path(destino_dir)
    carpeta.mkdir(parents=True, exist_ok=True)
    final = carpeta / f"pagos-{_sello()}.db"
    parcial = final.with_suffix(".db.parcial")
    try:
        _volcar(origen, parcial)
        verificar(parcial)
        if n := perdidos(parcial, carpeta):
            raise ValueError(f"no se copia: faltan {n} pagos de la última copia; restaurar la base (DESIGN.md, D8)")
        parcial.rename(final)
    finally:
        parcial.unlink(missing_ok=True)
    for vieja in sorted(carpeta.glob("pagos-*.db"))[:-guardar]:
        vieja.unlink()
    return str(final)


def restaurar(copia: str, destino: str) -> None:
    """Qué hacemos si se pierde la base de datos (DESIGN.md, D8): con api, respaldo y alerta parados, volcar la copia
    a un fichero aparte y verificarlo; solo entonces guardar la base actual como destino.antes-<sello> (con su -wal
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
        for apartada in apartar(config.DB_RUTA, DIRECTORIO):
            print(f"apartada, tiene pagos que la restaurada no: {apartada}")
    else:
        bucle()
