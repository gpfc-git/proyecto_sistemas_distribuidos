"""Inicialización de la base compartida por los procesos de P08."""

import sqlite3
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

from app import config
from app.comun import db

_PLAZO_S = 10.0  # El mismo presupuesto de espera que la conexión común.
_ESPERA_SQLITE_S = 0.1
_PAUSA_S = 0.05


def inicializar_sqlite(esquema: str) -> None:
    """Habilita WAL y publica el esquema completo en una transacción."""
    ruta = Path(config.DB_RUTA)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ddl = "BEGIN IMMEDIATE;\n" + db.ESQUEMA_COMUN + esquema + "\nCOMMIT;"
    limite = monotonic() + _PLAZO_S

    while True:
        espera = min(_ESPERA_SQLITE_S, max(0.0, limite - monotonic()))
        try:
            with closing(sqlite3.connect(ruta, timeout=espera, isolation_level=None)) as c:
                modo, = c.execute("PRAGMA journal_mode=WAL").fetchone()
                if modo != "wal":
                    raise RuntimeError(f"P08 necesita SQLite en WAL; modo obtenido: {modo}")
                c.executescript(ddl)
            return
        except sqlite3.OperationalError as error:
            codigo = getattr(error, "sqlite_errorcode", 0) & 0xFF
            restante = limite - monotonic()
            if codigo not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or restante <= 0:
                raise
            # Reabrir tras cerrar la conexión libera los locks de un intento incompleto.
            sleep(min(_PAUSA_S, restante))
