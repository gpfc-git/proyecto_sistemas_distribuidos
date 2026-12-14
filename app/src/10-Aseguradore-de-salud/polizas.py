"""Pólizas y cobertura. (Iván)."""


import uuid
import time
import threading

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

from . import seguridad
from . import documentacion as doc

TTL_CACHE = 5.0
_cache: dict[str, tuple[float, str]] = {}
_cerrojo = threading.Lock()

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS polizas (id TEXT PRIMARY KEY, titular TEXT NOT NULL, plan TEXT NOT NULL,
  iban TEXT NOT NULL, dueno TEXT, creado REAL DEFAULT (unixepoch('subsec')));
"""

PLANES = {
    "basico": {"ingreso": 3000},
    "completo": {"ingreso": 0, "urgencia": 0},
    "urgencias": {"urgencia": 0},
}

ACTOS = {acto for actos in PLANES.values() for acto in actos}

def cubre(plan: str, acto: str) -> bool:
    """¿Este plan cubre este acto?"""
    return acto in PLANES.get(plan, {})

def obtener(c, poliza_id: str) -> dict | None:
    """Devuelve la póliza como dict o None si no existe. La usa siniestros.py."""
    fila = c.execute("SELECT * FROM polizas WHERE id=?", (poliza_id,)).fetchone()
    return dict(fila) if fila else None

def copago(plan: str, acto: str) -> int:
    """Copago en céntimos. Lanza ValueError si el plan no cubre el acto (no es lo mismo que copago 0)."""
    if not cubre(plan, acto):
        raise ValueError(f"plan {plan} no cubre acto {acto}")
    return PLANES[plan][acto]


class NuevaPoliza(BaseModel):
    """Cuerpo del POST según el contrato P07. extra='forbid': un campo de más es un 400."""
    
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [
        {"titular": "ana", "plan": "basico", "iban": "ES0000000000000000000001"}]})
    titular: str = Field(min_length=1, max_length=200)
    plan: str = Field(min_length=1, max_length=200)
    iban: str = Field(min_length=1, max_length=200)
    
@router.post("/polizas", status_code=201, tags=[doc.POLIZAS], summary="Dar de alta una póliza",
             description="Planes: basico (copago 30 € por ingreso), completo (sin copago) y urgencias (no cubre ingresos). "
                         "Con la misma Idempotency-Key devuelve la misma póliza, no crea otra.",
             responses=doc.respuestas(400, 401, 403, 409, 429))
def crear_poliza(p: NuevaPoliza, idempotency_key: str | None = Header(default=None, max_length=100),
                  u: dict = Depends(auth.con_rol("servicio"))):
    if p.plan not in PLANES:
        raise HTTPException(400, {"error": "plan_invalido", "detalle": f"plan {p.plan} no existe"})
    def hacer(c):
        pid = "pol-" + uuid.uuid4().hex[:12]
        c.execute("INSERT INTO polizas (id, titular, plan, iban, dueno) VALUES (?,?,?,?,?)",
                  (pid, p.titular, p.plan, p.iban, u["sub"]))
        return {"poliza": pid, "titular": p.titular, "plan": p.plan}
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/polizas", p.model_dump(), hacer)

def _plan_de(poliza_id: str) -> str | None:
    """Devuelve el plan de la póliza o None si no existe."""
    ahora = time.monotonic()
    with _cerrojo:
        guardado = _cache.get(poliza_id)
    if guardado and guardado[0] > ahora:
        return guardado[1]
    with lectura() as c:
        poliza = obtener(c, poliza_id)
    if poliza is None:
        return None                               # no se guarda el «no existe»
    with _cerrojo:
        if len(_cache) > 10_000:                  # que no crezca sin límite
            _cache.clear()
        _cache[poliza_id] = (ahora + TTL_CACHE, poliza["plan"])
    return poliza["plan"]

@router.get("/polizas/{poliza_id}/cobertura", tags=[doc.HOSPITAL], summary="¿Está cubierto? Cobertura y copago antes de ingresar",
            description="La llama el Hospital antes de cada ingreso. Contesta en milisegundos (caché de 5 s por póliza) "
                        "y sigue contestando aunque Pagos esté caído. Solo Hospital o inspector.",
            responses=doc.respuestas(400, 401, 403, 404, 429))
def cobertura(poliza_id: str = Path(max_length=200),acto: str = Query(min_length=1, max_length=50), u: dict = Depends(seguridad.solo(seguridad.es_hospital, seguridad.es_inspector))):
    
    if acto not in ACTOS:
        raise HTTPException(400, {"error": "acto_invalido", "detalle": f"acto {acto} no existe"})
    plan = _plan_de(poliza_id)
    if plan is None:
        raise HTTPException(404, {"error": "no_existe", "detalle": f"póliza {poliza_id}"})
    cubierto = cubre(plan, acto)
    copago_cent = copago(plan, acto) if cubierto else 0
    return {"poliza": poliza_id, "acto": acto, "cubierto": cubierto, "copago_cent": copago_cent}

def auditoria(c) -> dict:
   return {"polizas": c.execute("SELECT COUNT(*) FROM polizas").fetchone()[0]}