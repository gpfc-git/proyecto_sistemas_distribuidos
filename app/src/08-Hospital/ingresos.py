"""Ingresos, altas y camas. (Andrea)."""
from fastapi import APIRouter

router = APIRouter(prefix="/v1")

IMPORTE_INGRESO_CENT= 50000

ESQUEMA = """
CREATE TABLE IF NOT EXISTS camas (
  id_cama TEXT PRIMARY KEY,
  planta INTEGER NOT NULL,
  paciente TEXT UNIQUE
);
INSERT OR IGNORE INTO camas (id_cama, planta)
VALUES ('101', 1), ('102', 1), ('201', 2), ('202', 2);
"""

def de_paciente(c, paciente_id: str) -> list[dict]:
    """Ingresos de un paciente. La usa pacientes.py para la historia."""
    raise NotImplementedError("de_paciente() pendiente en ingresos.py")


def auditoria(c) -> dict:
    return {}  # pendiente: camas_totales, camas_ocupadas, ingresos, altas
