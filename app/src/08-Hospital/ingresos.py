"""Ingresos, altas y camas. (Andrea)."""
from fastapi import APIRouter, Depends

from app.comun import auth
from app.comun.db import lectura

router = APIRouter(prefix="/v1")

IMPORTE_INGRESO_CENT = 50000

ESQUEMA = """
CREATE TABLE IF NOT EXISTS camas (
  id_cama TEXT PRIMARY KEY,
  planta INTEGER NOT NULL,
  paciente TEXT UNIQUE
);
INSERT OR IGNORE INTO camas (id_cama, planta)
VALUES ('101', 1), ('102', 1), ('201', 2), ('202', 2);
CREATE TABLE IF NOT EXISTS ingresos (
  id TEXT PRIMARY KEY,
  paciente TEXT NOT NULL,
  poliza TEXT NOT NULL,
  id_cama TEXT NOT NULL,
  motivo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'activo' CHECK (estado IN ('activo', 'alta')),
  cobertura TEXT NOT NULL CHECK (cobertura IN ('cubierto', 'pendiente', 'no_cubierto')),
  importe_cent INTEGER NOT NULL CHECK (importe_cent >= 0),
  creado TEXT NOT NULL,
  alta TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ingreso_activo_por_paciente
ON ingresos (paciente) WHERE estado = 'activo';
CREATE UNIQUE INDEX IF NOT EXISTS ingreso_activo_por_cama
ON ingresos (id_cama) WHERE estado = 'activo';
"""


@router.get("/camas")
def camas_libres(u: dict = Depends(auth.con_rol("servicio", "inspector"))):
    with lectura() as c:
        filas = c.execute(
            "SELECT planta, SUM(paciente IS NULL) AS libres "  # planta llena = 0, no desaparece
            "FROM camas GROUP BY planta"
        ).fetchall()
    return {"libres_por_planta": {f["planta"]: f["libres"] for f in filas}}


def de_paciente(c, paciente_id: str) -> list[dict]:
    """Ingresos de un paciente. La usa pacientes.py para la historia."""
    filas = c.execute(
        "SELECT id, paciente, id_cama, motivo, estado, cobertura, importe_cent, creado, alta "
        "FROM ingresos WHERE paciente=? ORDER BY creado, id", (paciente_id,)
    ).fetchall()
    return [dict(f) for f in filas]


def auditoria(c) -> dict:
    camas = c.execute(
        "SELECT COUNT(*) AS camas_totales, COUNT(paciente) AS camas_ocupadas FROM camas"
    ).fetchone()
    ingresos = c.execute(
        "SELECT COUNT(*) AS ingresos, COUNT(alta) AS altas FROM ingresos"
    ).fetchone()
    return {**dict(camas), **dict(ingresos)}


