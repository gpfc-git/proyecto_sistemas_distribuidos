"""Pólizas y cobertura. (Iván)."""

from fastapi import APIRouter

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS polizas (id TEXT PRIMARY KEY, titular TEXT NOT NULL, plan TEXT NOT NULL,
  iban TEXT NOT NULL, dueno TEXT, creado REAL DEFAULT (unixepoch('subsec')));
"""

def obtener(c, poliza_id: str) -> dict | None:
    """Devuelve la póliza como dict o None si no existe. La usa siniestros.py."""
    raise NotImplementedError("Implementad la función obtener() en polizas.py")

def copago(plan: str, acto: str) -> int:
    """Copago en céntimos para un plan y un acto (p. ej. 'ingreso')."""
    raise NotImplementedError("Implementad la función copago() en polizas.py")

def auditoria(c) -> dict:
   return {"polizas": c.execute("SELECT COUNT(*) FROM polizas").fetchone()[0]}