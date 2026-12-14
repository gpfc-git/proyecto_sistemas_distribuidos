"""Siniestros. Dueño: Alejandro.

Un siniestro es lo que la aseguradora le debe al hospital por un ingreso.
Regla de la ficha: UN siniestro por ingreso, aunque el hospital lo mande dos veces.
Lo garantizamos en dos capas:
  1. Idempotency-Key: la misma petición repetida devuelve la misma respuesta (sesión 7).
  2. UNIQUE(ingreso) en la tabla: aunque llegue con otra clave (o por el evento alta.medica),
     no se crea otro; se devuelve el que ya había. BEGIN IMMEDIATE evita las carreras (sesiones 5 y 6).

El copago lo restamos nosotros (acuerdo con el Hospital): nos mandan el importe completo del ingreso
(total_cent) y pagamos importe_cent = total − copago del plan. Estados al crear:
  pendiente    → hay algo que pagar (lo coge pagador.py)
  sin_importe  → el copago cubre todo el importe: no hay nada que pagar
  no_cubierto  → la póliza no existe o su plan no cubre el ingreso: no se paga
"""
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

from . import polizas, seguridad
from . import documentacion as doc

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS siniestros (id TEXT PRIMARY KEY, poliza TEXT NOT NULL, ingreso TEXT NOT NULL UNIQUE,
  importe_cent INTEGER NOT NULL,         -- lo que pagamos al hospital: total_cent − copago_cent
  total_cent INTEGER NOT NULL,           -- lo que pidió el hospital (importe completo del ingreso)
  copago_cent INTEGER NOT NULL DEFAULT 0,
  estado TEXT NOT NULL DEFAULT 'pendiente', pago_id TEXT,
  iban_hospital TEXT,                    -- a quién se paga; llega en alta.medica (NULL: IBAN_HOSPITAL del .env)
  creado REAL DEFAULT (unixepoch('subsec')),
  intentos INTEGER NOT NULL DEFAULT 0,   -- respuestas de error de Pagos para este siniestro (pagador.py)
  proximo REAL NOT NULL DEFAULT 0);      -- no se vuelve a intentar antes de esta hora (espera creciente)
"""

CAMPOS = "id, poliza, ingreso, total_cent, copago_cent, importe_cent, estado, pago_id"
ACTO = "ingreso"          # un siniestro siempre es por un ingreso


class NuevoSiniestro(BaseModel):
    """Cuerpo del POST según el contrato P07. extra='forbid': un campo de más es un 400."""
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [
        {"poliza": "pol-aa9a6ce36289", "ingreso": "ing-2026-0001", "importe_cent": 150000}]})
    poliza: str = Field(min_length=1, max_length=200)
    ingreso: str = Field(min_length=1, max_length=200)
    importe_cent: int = Field(ge=0, le=100_000_000)      # nada de importes negativos


def _fila(c, columna: str, valor: str) -> dict | None:
    f = c.execute(f"SELECT {CAMPOS} FROM siniestros WHERE {columna}=?", (valor,)).fetchone()
    return dict(f) if f else None


def liquidar(plan: str | None, total_cent: int) -> tuple[str, int, int]:
    """Regla del copago, sin base de datos: (estado, copago_cent, importe_cent a pagar)."""
    if plan is None or not polizas.cubre(plan, ACTO):
        return "no_cubierto", 0, 0
    copago = min(polizas.copago(plan, ACTO), total_cent)
    importe = total_cent - copago
    return ("pendiente" if importe > 0 else "sin_importe"), copago, importe


def crear(c, poliza: str, ingreso: str, importe_cent: int, iban_hospital: str | None = None) -> dict:
    """Crea el siniestro, o devuelve el que ya existe para ese ingreso. La usa eventos_entrada.py.
    `iban_hospital` es la cuenta a la que se paga, la que manda el Hospital en alta.medica. Si el ingreso
    ya tenía siniestro no se toca: un evento repetido no cambia a quién se paga ni cuánto.
    `importe_cent` es el importe completo que manda el Hospital; el copago se resta aquí.
    `c` es la conexión de una transacción abierta (BEGIN IMMEDIATE): el INSERT y la lectura
    van juntos y nadie más escribe en medio."""
    sid = uuid.uuid4().hex[:12]
    # Si el ingreso ya tiene siniestro, el UNIQUE hace que el INSERT no haga nada (sin error).
    p = polizas.obtener(c, poliza)
    estado, copago, a_pagar = liquidar(p["plan"] if p else None, importe_cent)
    c.execute("INSERT INTO siniestros (id, poliza, ingreso, total_cent, copago_cent, importe_cent, estado, "
              "iban_hospital) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(ingreso) DO NOTHING",
              (sid, poliza, ingreso, importe_cent, copago, a_pagar, estado, iban_hospital))
    return _fila(c, "ingreso", ingreso)      # el nuevo o el que ya había


@router.post("/siniestros", status_code=201, tags=[doc.HOSPITAL], summary="Abrir el siniestro de un ingreso",
             description="Uno por ingreso, aunque llegue dos veces o con otra clave. El importe es el total en céntimos: "
                         "restamos el copago del plan y lo pagamos al Hospital a través de Pagos, una sola vez.",
             responses=doc.respuestas(400, 401, 403, 404, 409, 429))
def nuevo(s: NuevoSiniestro, idempotency_key: str | None = Header(default=None, max_length=100),
          u: dict = Depends(seguridad.solo(seguridad.es_hospital))):
    """Lo llama el Hospital al dar de alta un ingreso. Solo el Hospital: otro servicio con rol «servicio»
    (un token robado) recibe 403 (seguridad.py)."""
    def hacer(c):
        if polizas.obtener(c, s.poliza) is None:
            raise HTTPException(404, {"error": "no_existe", "detalle": f"póliza {s.poliza}"})
        return crear(c, s.poliza, s.ingreso, s.importe_cent)
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/siniestros", s.model_dump(), hacer)


@router.get("/siniestros/{sid}", tags=[doc.HOSPITAL], summary="Estado de un siniestro",
            description="pendiente → en_pago → pagado, o rechazado / retenido / no_cubierto. "
                        "Solo el Hospital, el titular de la póliza o un inspector.",
            responses=doc.respuestas(401, 403, 404, 429))
def leer(sid: str, u: dict = Depends(auth.usuario_actual)):
    """Estado del siniestro. Solo el Hospital, el titular de la póliza o un inspector."""
    with lectura() as c:
        s = _fila(c, "id", sid)
        if not s:
            raise HTTPException(404, {"error": "no_existe", "detalle": f"siniestro {sid}"})
        poliza = polizas.obtener(c, s["poliza"])
    titular = poliza["titular"] if poliza else None
    puede = seguridad.es_hospital(u) or seguridad.es_inspector(u) or u["sub"] == titular   # POR OBJETO
    if not puede:
        seguridad.anotar("acceso_denegado", u.get("sub"), f"leer siniestro {sid}")
        raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el hospital, el titular o un inspector"})
    return s


def auditoria(c) -> dict:
    """Para el inspector: cuántos siniestros hay y cuánto se ha pagado (debe cuadrar con Pagos)."""
    n = c.execute("SELECT COUNT(*) FROM siniestros").fetchone()[0]
    pagados = c.execute("SELECT COALESCE(SUM(importe_cent), 0) FROM siniestros WHERE estado='pagado'").fetchone()[0]
    retenidos = c.execute("SELECT COUNT(*) FROM siniestros WHERE estado='retenido'").fetchone()[0]
    return {"siniestros": n, "pagados_cent": pagados, "siniestros_retenidos": retenidos}
