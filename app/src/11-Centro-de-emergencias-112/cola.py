"""Cola persistente y registro local de escalados del Centro de Emergencias 112."""
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from math import isfinite
from time import time
from uuid import uuid4

from app import config
from app.comun import db

PLAZO_CRITICO_S = 5.0
_ESPERA_SONDEO_S = 0.05

ESQUEMA = f"""
CREATE TABLE IF NOT EXISTS cola_incidentes (
    incidente_id TEXT NOT NULL PRIMARY KEY REFERENCES incidentes(id),
    disponible_en REAL NOT NULL,
    intentos INTEGER NOT NULL DEFAULT 0 CHECK (intentos >= 0),
    token_reserva TEXT,
    reserva_hasta REAL,
    vence_critico_en REAL,
    escalado_en REAL,
    CHECK ((token_reserva IS NULL) = (reserva_hasta IS NULL))
);

CREATE INDEX IF NOT EXISTS cola_incidentes_criticos
ON cola_incidentes (vence_critico_en) WHERE vence_critico_en IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS incidentes_encolar_al_crear
AFTER INSERT ON incidentes WHEN NEW.estado = 'recibido'
BEGIN
    INSERT INTO cola_incidentes (incidente_id, disponible_en, vence_critico_en)
    VALUES (NEW.id, NEW.creado, CASE WHEN NEW.gravedad = 5 THEN NEW.creado + {PLAZO_CRITICO_S} END);
END;

INSERT INTO cola_incidentes (incidente_id, disponible_en, vence_critico_en)
SELECT id, creado, CASE WHEN gravedad = 5 THEN creado + {PLAZO_CRITICO_S} END
FROM incidentes WHERE estado = 'recibido'
ON CONFLICT (incidente_id) DO NOTHING;
"""

_SIGUIENTE_PENDIENTE = """
    FROM incidentes AS i JOIN cola_incidentes AS q ON q.incidente_id = i.id
    WHERE i.estado = 'recibido' AND q.disponible_en <= ?
      AND (q.reserva_hasta IS NULL OR q.reserva_hasta <= ?)
    ORDER BY i.gravedad DESC, i.creado ASC, i.rowid ASC LIMIT 1
"""

_CRITICOS_ELEGIBLES = """
    FROM cola_incidentes AS q JOIN incidentes AS i ON i.id = q.incidente_id
    WHERE q.vence_critico_en <= ? AND i.estado = 'recibido'
      AND (q.vence_critico_en <= ? OR q.disponible_en > i.creado)
    ORDER BY q.vence_critico_en, q.rowid LIMIT ?
"""


def _conectar_sondeo() -> sqlite3.Connection:
    # La inicialización común del esquema habilita WAL antes de arrancar la cola.
    c = sqlite3.connect(config.DB_RUTA, timeout=_ESPERA_SONDEO_S, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c


def es_contencion(error: BaseException) -> bool:
    """Reconoce un bloqueo, incluso si el rollback común enmascaró el BEGIN fallido."""
    return any(
        isinstance(causa, sqlite3.OperationalError)
        and getattr(causa, "sqlite_errorcode", 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
        for causa in (error, error.__context__)
    )


@dataclass(frozen=True)
class Reserva:
    incidente_id: str
    dueno: str = field(repr=False)
    ubicacion: str = field(repr=False)
    descripcion: str = field(repr=False)
    gravedad: int
    creado: float
    intento: int
    token: str = field(repr=False)
    vence_en: float


def reservar(*, duracion_s: float = 3.0) -> Reserva | None:
    """Toma el siguiente incidente disponible. SQLite puede señalar contención para reintentar."""
    if not isfinite(duracion_s) or duracion_s <= 0:
        raise ValueError("duracion_s debe ser positiva y finita")
    with closing(_conectar_sondeo()) as c:
        ahora = time()
        if not c.execute("SELECT 1 " + _SIGUIENTE_PENDIENTE, (ahora, ahora)).fetchall():
            return None

        c.execute("BEGIN IMMEDIATE")
        with c:
            ahora = time()
            incidente = c.execute(
                "SELECT i.id, i.dueno, i.ubicacion, i.descripcion, i.gravedad, i.creado, q.intentos "
                + _SIGUIENTE_PENDIENTE,
                (ahora, ahora),
            ).fetchone()
            if incidente is None:
                return None

            token = uuid4().hex
            vence_en = time() + duracion_s
            c.execute(
                """UPDATE cola_incidentes SET token_reserva = ?, reserva_hasta = ?, intentos = intentos + 1
                   WHERE incidente_id = ?""",
                (token, vence_en, incidente["id"]),
            )
        return Reserva(
            incidente_id=incidente["id"], dueno=incidente["dueno"], ubicacion=incidente["ubicacion"],
            descripcion=incidente["descripcion"], gravedad=incidente["gravedad"], creado=incidente["creado"],
            intento=incidente["intentos"] + 1, token=token, vence_en=vence_en,
        )


def reprogramar(reserva: Reserva, *, demora_s: float) -> bool:
    """Libera una reserva vigente y difiere su siguiente intento. False si se perdió la reserva."""
    if not isfinite(demora_s) or demora_s < 0:
        raise ValueError("demora_s debe ser no negativa y finita")
    with db.transaccion() as c:
        ahora = time()
        cambio = c.execute(
            """UPDATE cola_incidentes SET disponible_en = ?, token_reserva = NULL, reserva_hasta = NULL
               WHERE incidente_id = ? AND token_reserva = ? AND reserva_hasta > ?""",
            (ahora + demora_s, reserva.incidente_id, reserva.token, ahora),
        )
        return cambio.rowcount == 1


def confirmar_asignacion(
    reserva: Reserva, *, persistir_local: Callable[[sqlite3.Connection, Reserva], None] | None = None,
) -> bool:
    """Confirma una reserva vigente y ejecuta la escritura local opcional en la misma transacción."""
    with db.transaccion() as c:
        ahora = time()
        cambio = c.execute(
            """UPDATE incidentes SET estado = 'asignado', asignado_en = ?
               WHERE id = ? AND estado = 'recibido' AND EXISTS (
                   SELECT 1 FROM cola_incidentes
                   WHERE incidente_id = incidentes.id AND token_reserva = ? AND reserva_hasta > ?
               )""",
            (ahora, reserva.incidente_id, reserva.token, ahora),
        )
        if cambio.rowcount != 1:
            return False
        c.execute(
            """UPDATE cola_incidentes SET token_reserva = NULL, reserva_hasta = NULL, vence_critico_en = NULL
               WHERE incidente_id = ?""",
            (reserva.incidente_id,),
        )
        if persistir_local is not None:
            persistir_local(c, reserva)
        return True


def escalar_criticos(
    *, anticipacion_s: float = 2.0, anticipacion_reintento_s: float | None = None, limite: int = 100,
) -> list[str]:
    """Marca los críticos cercanos al plazo, incluso si tienen reserva o demora de reintento."""
    if not isfinite(anticipacion_s) or not 0 < anticipacion_s < PLAZO_CRITICO_S:
        raise ValueError("anticipacion_s debe estar entre cero y el plazo crítico")
    if anticipacion_reintento_s is None:
        anticipacion_reintento_s = anticipacion_s
    if not anticipacion_s <= anticipacion_reintento_s < PLAZO_CRITICO_S:
        raise ValueError("anticipacion_reintento_s debe estar entre anticipacion_s y el plazo crítico")
    if limite <= 0:
        raise ValueError("limite debe ser positivo")
    with closing(_conectar_sondeo()) as c:
        ahora = time()
        if not c.execute(
            "SELECT 1 " + _CRITICOS_ELEGIBLES, (ahora + anticipacion_reintento_s, ahora + anticipacion_s, 1),
        ).fetchall():
            return []

        c.execute("BEGIN IMMEDIATE")
        with c:
            ahora = time()
            filas = c.execute(
                """UPDATE cola_incidentes SET escalado_en = ?, vence_critico_en = NULL
                   WHERE incidente_id IN (SELECT q.incidente_id """
                + _CRITICOS_ELEGIBLES + ") RETURNING incidente_id",
                (ahora, ahora + anticipacion_reintento_s, ahora + anticipacion_s, limite),
            ).fetchall()
        return [fila[0] for fila in filas]
