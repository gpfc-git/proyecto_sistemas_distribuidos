"""Persistencia de incidentes con las conexiones de SQLite de la plantilla."""
import sqlite3
import time
from uuid import uuid4

from .modelos import EstadoDeIncidente, EstadoIncidente, NuevoIncidente

ESQUEMA = """
CREATE TABLE IF NOT EXISTS incidentes (
    id TEXT NOT NULL PRIMARY KEY,
    dueno TEXT NOT NULL,
    ubicacion TEXT NOT NULL,
    gravedad INTEGER NOT NULL CHECK (typeof(gravedad) = 'integer' AND gravedad BETWEEN 1 AND 5),
    descripcion TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('recibido', 'asignado', 'en_camino', 'cerrado')),
    creado REAL NOT NULL,
    asignado_en REAL
);

CREATE INDEX IF NOT EXISTS incidentes_pendientes_prioridad
ON incidentes (gravedad DESC, creado ASC) WHERE estado = 'recibido';
"""


def crear_incidente(c: sqlite3.Connection, dueno: str, nuevo: NuevoIncidente) -> EstadoDeIncidente:
    incidente = EstadoDeIncidente(id=uuid4().hex, estado=EstadoIncidente.RECIBIDO)
    c.execute(
        """INSERT INTO incidentes (id, dueno, ubicacion, gravedad, descripcion, estado, creado)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (incidente.id, dueno, nuevo.ubicacion, nuevo.gravedad, nuevo.descripcion, incidente.estado, time.time()),
    )
    return incidente


def obtener_incidente(c: sqlite3.Connection, id: str) -> sqlite3.Row | None:
    return c.execute("SELECT id, dueno, estado FROM incidentes WHERE id = ?", (id,)).fetchone()


def auditoria(c: sqlite3.Connection) -> dict[str, int]:
    """Cuenta cada incidente una vez, incluso si tiene reserva, reintento o escalado local."""
    recibidos, asignados, pendientes, cerrados = c.execute(
        """SELECT COUNT(*),
                  COUNT(CASE WHEN estado IN ('asignado', 'en_camino') THEN 1 END),
                  COUNT(CASE WHEN estado = 'recibido' THEN 1 END),
                  COUNT(CASE WHEN estado = 'cerrado' THEN 1 END)
           FROM incidentes"""
    ).fetchone()
    return dict(recibidos=recibidos, asignados=asignados, pendientes=pendientes, cerrados=cerrados)
