"""Pacientes e historia clínica. (Kevin)."""
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

from . import ingresos

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pacientes (
  id TEXT PRIMARY KEY,
  nombre TEXT NOT NULL,
  poliza TEXT NOT NULL
);
"""


class NuevoPaciente(BaseModel):
    model_config = ConfigDict(extra="forbid")          # un campo de más -> 400
    id: str = Field(min_length=1, max_length=200)
    nombre: str = Field(min_length=1, max_length=200)
    poliza: str = Field(min_length=1, max_length=200)


def obtener(c, paciente_id: str) -> dict | None:
    """El paciente, o None si no existe. La usa ingresos.py."""
    f = c.execute("SELECT id, nombre, poliza FROM pacientes WHERE id=?", (paciente_id,)).fetchone()
    return dict(f) if f else None


@router.post("/pacientes", status_code=201)
def crear(p: NuevoPaciente, idempotency_key: str | None = Header(default=None),
          u: dict = Depends(auth.con_rol("servicio"))):
    if not idempotency_key:
        raise HTTPException(400, {"error": "falta_idempotency_key",
                                  "detalle": "cabecera Idempotency-Key obligatoria"})

    def hacer(c):
        try:
            c.execute("INSERT INTO pacientes (id, nombre, poliza) VALUES (?,?,?)",
                      (p.id, p.nombre, p.poliza))
        except sqlite3.IntegrityError:
            raise HTTPException(409, {"error": "paciente_existe", "detalle": p.id})
        return {"id": p.id, "nombre": p.nombre, "poliza": p.poliza}
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/pacientes", p.model_dump(), hacer)


@router.get("/pacientes/{id}/historia")
def historia(id: str, u: dict = Depends(auth.usuario_actual)):
    with lectura() as c:
        pac = obtener(c, id)
        if not pac:
            raise HTTPException(404, {"error": "no_existe", "detalle": id})
        # autorización POR OBJETO: el propio paciente o su médico (rol profesional)
        if u["sub"] != id and u.get("rol") != "profesional":
            raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el paciente o su médico"})
        return {"paciente": pac, "ingresos": ingresos.de_paciente(c, id)}


def auditoria(c) -> dict:
    return {}


def al_recibir_evento(c, evento: dict) -> None:
    """Falla a propósito hasta que exista: así quien lo envía reintenta y el evento no se pierde."""
    if evento["tipo"] == "incidente.asignado":
        raise NotImplementedError("incidente.asignado pendiente en pacientes.py")