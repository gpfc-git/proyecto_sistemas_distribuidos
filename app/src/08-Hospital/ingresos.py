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
    raise NotImplementedError("de_paciente() pendiente en ingresos.py")


def auditoria(c) -> dict:
    return {}  # pendiente: camas_totales, camas_ocupadas, ingresos, altas


