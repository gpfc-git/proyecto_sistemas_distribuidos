"""Nuestros endpoints HTTP. RESPONSABLE: Gonzalo.

La API nunca llama al Banco. Guarda lo pedido y responde; el worker de la saga
(saga/motor.py, Pablo) hace la parte del dinero. Ver DESIGN.md, decisión D1.
"""
import hashlib
import json

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

from ..core import modelo
from . import informes

router = APIRouter(prefix="/v1")


class NuevoPago(BaseModel):
    """Cuerpo de POST /v1/pagos, copiado del contrato (additionalProperties: false)."""
    model_config = ConfigDict(extra="forbid")
    pagador_iban: str = Field(min_length=1, max_length=200)
    cobrador_iban: str = Field(min_length=1, max_length=200)
    importe_cent: int = Field(strict=True, ge=0, le=100_000_000)
    concepto: str = Field(min_length=1, max_length=200)


# Lo que ve quien consulta un pago; paso, lease_*, proximo e intentos son internos de la saga.
PUBLICOS = ("id", "estado", "pagador_iban", "cobrador_iban", "importe_cent", "concepto", "motivo", "creado", "actualizado")


@router.post("/pagos", status_code=201)
def crear_pago(cuerpo: NuevoPago, u: dict = Depends(auth.con_rol("servicio")),
               idempotency_key: str | None = Header(default=None, max_length=100)):
    """201 {id, estado: "pendiente"}. No llama al Banco: el worker de la saga hace el cargo (D1)."""
    # Fuera de la clave, como el resto de validaciones: corregir y reintentar con la misma clave funciona (D12).
    if cuerpo.pagador_iban == cuerpo.cobrador_iban:
        raise HTTPException(400, {"error": "mismo_iban", "detalle": "pagador y cobrador no pueden ser la misma cuenta"})

    def hacer(c):
        # Derivado de (sub, clave): tras restaurar una copia, el reintento del cliente recrea el mismo id
        # y las claves del Banco (D4) coinciden, así que el Banco no cobra dos veces (D8).
        pid = hashlib.sha256(f"{u['sub']}\n{idempotency_key}".encode()).hexdigest()[:12]
        c.execute("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto) "
                  "VALUES (?,?,?,?,?,?)",
                  (pid, u["sub"], cuerpo.pagador_iban, cuerpo.cobrador_iban, cuerpo.importe_cent, cuerpo.concepto))
        return {"id": pid, "estado": modelo.PENDIENTE}   # estado y paso: valores por defecto del ESQUEMA

    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/pagos", cuerpo.model_dump(), hacer)


@router.get("/pagos/{pago_id}")
def leer_pago(pago_id: str, u: dict = Depends(auth.usuario_actual)):
    """200 con los campos PUBLICOS. Solo el servicio que lo creó o un inspector (DESIGN.md, D6)."""
    with lectura() as c:
        f = c.execute("SELECT * FROM pagos WHERE id=?", (pago_id,)).fetchone()
    if not f:
        raise HTTPException(404, {"error": "no_existe", "detalle": pago_id})
    if f["creador"] != u["sub"] and u.get("rol") != "inspector":   # autorización por objeto (D6)
        raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el servicio que lo creó o un inspector"})
    return {k: f[k] for k in PUBLICOS}


@router.post("/pagos/{pago_id}/reembolso", status_code=201)
def reembolsar(pago_id: str, cuerpo: dict, u: dict = Depends(auth.con_rol("servicio")),
               idempotency_key: str | None = Header(default=None, max_length=100)):
    """201 {id, estado}. Reembolso completo, solo el creador, un solo intento (DESIGN.md, D6 y D13).
    Marca el pago con paso = reembolso_cargo; el worker de la saga hace el resto.
    El cuerpo es un objeto sin campos definidos en el contrato: solo cuenta para la Idempotency-Key."""
    # Fuera de la clave: lo que aún puede cambiar no se guarda con ella (D13), así el cliente reintenta luego.
    with lectura() as c:
        f = c.execute("SELECT creador, estado FROM pagos WHERE id=?", (pago_id,)).fetchone()
    if not f:
        raise HTTPException(404, {"error": "no_existe", "detalle": pago_id})
    if f["creador"] != u["sub"]:
        raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el servicio que creó el pago"})
    if f["estado"] in (modelo.PENDIENTE, modelo.CARGADO):
        raise HTTPException(409, {"error": "aun_en_curso", "detalle": "el pago aún no ha terminado; reintentad luego"})

    def hacer(c):
        # Dentro de BEGIN IMMEDIATE: releer es seguro. Estas negativas son definitivas y sí se guardan.
        f = c.execute("SELECT estado, paso, motivo FROM pagos WHERE id=?", (pago_id,)).fetchone()
        if (f["estado"], f["paso"]) != (modelo.COMPLETADO, modelo.PASO_FIN):
            raise HTTPException(409, {"error": "no_reembolsable", "detalle": f"estado {f['estado']}, paso {f['paso']}"})
        if f["motivo"]:   # en completado/fin solo lo deja un reembolso fallido (saga/motor.py)
            raise HTTPException(409, {"error": "reembolso_ya_intentado", "detalle": f["motivo"]})
        c.execute("UPDATE pagos SET paso=?, proximo=0, intentos=0, actualizado=unixepoch('subsec') WHERE id=?",
                  (modelo.PASO_REEMBOLSO_CARGO, pago_id))
        return {"id": pago_id, "estado": modelo.COMPLETADO}   # pasa a reembolsado cuando la saga termine

    # json.dumps lo deja en ASCII: huella() fallaría (500) con un "\ud800" suelto, que es JSON válido pero no UTF-8.
    return ejecutar_idempotente(idempotency_key, u["sub"], f"/v1/pagos/{pago_id}/reembolso",
                                {"cuerpo": json.dumps(cuerpo, sort_keys=True)}, hacer)


@router.get("/analitica/pagos", dependencies=[Depends(auth.con_rol("inspector"))])
def analitica():
    """S12: cálculo por lotes sobre nuestros datos. Ruta extra; el contrato permite añadir rutas."""
    return informes.analitica()


@router.get("/panel", response_class=HTMLResponse)
def panel():
    """Página pública del QR de la defensa: pagos por estado de la base compartida. Ruta extra."""
    return informes.panel()
