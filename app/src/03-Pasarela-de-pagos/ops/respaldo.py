"""S9: periodic copy of the SQLite database to a second volume. OWNER: Gonzalo.

The decision (CP, why a backup and not a replica) is in DESIGN.md, D8.

Run it as its own container in compose.pagos.yaml (not inside the API processes, or every
worker would copy at once):  python -m app.src.03-Pasarela-de-pagos.ops.respaldo
"""


def copiar(origen: str, destino_dir: str) -> str:
    """Consistent copy with sqlite3.Connection.backup(), named by timestamp. Returns its path.

    TODO (Gonzalo): keep the last N copies, delete older ones.
    """
    raise NotImplementedError


def restaurar(copia: str, destino: str) -> None:
    """What we do if the database is lost: stop api, copy back, start. Also documented in DESIGN.md.

    TODO (Gonzalo)
    """
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo): loop copiar() every RESPALDO_SEGUNDOS")
