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
CREATE TABLE IF NOT EXISTS incidentes (
  id TEXT PRIMARY KEY,
  incidente_id TEXT UNIQUE,
  llamante TEXT,
  gravedad INTEGER,
  prioridad TEXT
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
        lista = ingresos.de_paciente(c, id)
        # autorización POR OBJETO: el propio paciente o SU médico (el profesional que lo ingresó)
        es_su_medico = u.get("rol") == "profesional" and any(i.get("medico") == u["sub"] for i in lista)
        if u["sub"] != id and not es_su_medico:
            raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el paciente o su médico"})
        return {"paciente": pac, "ingresos": lista}


def auditoria(c) -> dict:
    n = c.execute("SELECT COUNT(*) FROM incidentes").fetchone()[0]
    return {"incidentes_recibidos": n}


def al_recibir_evento(c, evento: dict) -> None:
    """Se llama UNA vez por id de evento, dentro de una transacción."""
    if evento["tipo"] == "incidente.asignado":
        # Solo se registra el aviso: no se crea ingreso ni se ocupa cama hasta identificar al paciente.
        d = evento.get("datos")
        d = d if isinstance(d, dict) else {}
        c.execute("INSERT OR IGNORE INTO incidentes (id, incidente_id, llamante, gravedad, prioridad) "
                  "VALUES (?,?,?,?,?)",
                  (evento["id"], d.get("incidente_id"), d.get("llamante"), d.get("gravedad"), d.get("prioridad")))
