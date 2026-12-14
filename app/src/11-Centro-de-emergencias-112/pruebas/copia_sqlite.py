"""Copia o restaura una SQLite del P08 hacia un archivo nuevo y verificado."""
import argparse
import json
import sqlite3
from contextlib import closing
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


TABLAS = ("incidentes", "cola_incidentes", "idempotencia", "outbox", "eventos_recibidos")


def comprobar(conexion):
    if conexion.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Falló integrity_check")
    if conexion.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Falló foreign_key_check")
    if conexion.execute(
        """SELECT 1 FROM incidentes AS i WHERE i.estado = 'recibido'
           AND NOT EXISTS (SELECT 1 FROM cola_incidentes WHERE incidente_id = i.id)
           LIMIT 1"""
    ).fetchone() is not None:
        raise ValueError("Hay incidentes recibidos sin cola")
    return {
        tabla: conexion.execute(f"SELECT count(*) FROM {tabla}").fetchone()[0]
        for tabla in TABLAS
    }


def copiar(origen: Path, destino: Path, timeout: float = 30) -> dict[str, int]:
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("El timeout debe ser positivo y finito")
    for sufijo in ("", "-wal", "-shm", "-journal"):
        archivo = destino.with_name(destino.name + sufijo)
        if archivo.exists() or archivo.is_symlink():
            raise FileExistsError(archivo)
    limite = monotonic() + timeout

    def comprobar_plazo(_estado, _pendientes, _total):
        if monotonic() >= limite:
            raise TimeoutError("Se agotó el plazo de copia SQLite")

    uri = origen.resolve(strict=True).as_uri() + "?mode=ro"
    # El directorio privado se crea en el mismo sistema de archivos que el destino.
    with TemporaryDirectory(prefix=".copia-p08-", dir=destino.parent) as temporal:
        copia = Path(temporal) / "p08.sqlite"
        copia.touch(mode=0o600)
        with closing(sqlite3.connect(uri, uri=True, timeout=min(timeout, 1))) as lectura, \
                closing(sqlite3.connect(copia, timeout=min(timeout, 1))) as escritura:
            lectura.backup(escritura, pages=128, progress=comprobar_plazo, sleep=0.05)
            modo, = escritura.execute("PRAGMA journal_mode=DELETE").fetchone()
            if modo != "delete":
                raise ValueError("La copia requiere un archivo SQLite autónomo")
            resumen = comprobar(escritura)
        # Publica el resultado completo y falla si otro proceso creó el destino.
        destino.hardlink_to(copia)
    return resumen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origen", type=Path)
    parser.add_argument("destino", type=Path, help="archivo nuevo en un directorio existente")
    parser.add_argument("--timeout", type=float, default=30, help="plazo de la copia en segundos")
    args = parser.parse_args()
    try:
        resumen = copiar(args.origen, args.destino, args.timeout)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Error de copia SQLite: {error}\n")
    print(json.dumps({"integridad": "ok", "filas": resumen}, ensure_ascii=False))


if __name__ == "__main__":
    main()
