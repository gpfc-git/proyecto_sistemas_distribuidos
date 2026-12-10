"""Siniestros. Dueño: (Alejandro)."""

from fastapi import APIRouter

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS siniestros (id TEXT PRIMARY KEY, poliza TEXT NOT NULL, ingreso TEXT NOT NULL UNIQUE,
  importe_cent INTEGER NOT NULL, estado TEXT NOT NULL DEFAULT 'pendiente', pago_id TEXT,
  creado REAL DEFAULT (unixepoch('subsec')));
"""

def crear(c, poliza: str, ingreso: str, importe_cent: int) -> dict:
    """Crea el siniestro (o devuelve el que ya existe para ese ingreso). La usa eventos_entrada.py."""
    raise NotImplementedError

def auditoria(c) -> dict:

    return {"siniestros": 0, "pagados_cent": 0}  ## FALTA POR IMPLEMENTAR: contad siniestros y sumad importe_cent de los pagados

