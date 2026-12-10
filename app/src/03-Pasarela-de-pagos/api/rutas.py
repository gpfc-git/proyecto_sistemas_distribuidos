"""Our HTTP endpoints. OWNER: Gonzalo.

The API never calls the Banco. It stores what was asked and answers; the saga worker
(saga/motor.py, Pablo) does the money part. See DESIGN.md, decision D1.

Every route that is not written yet answers 501, so /docs already shows the full contract.
"""
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth

from . import informes

router = APIRouter(prefix="/v1")


def pendiente_de_hacer(que: str):
    raise HTTPException(501, {"error": "sin_implementar", "detalle": que})


class NuevoPago(BaseModel):
    """Body of POST /v1/pagos, copied from the contract (additionalProperties: false)."""
    model_config = ConfigDict(extra="forbid")
    pagador_iban: str = Field(min_length=1, max_length=200)
    cobrador_iban: str = Field(min_length=1, max_length=200)
    importe_cent: int = Field(strict=True, ge=0, le=100_000_000)
    concepto: str = Field(min_length=1, max_length=200)


@router.post("/pagos", status_code=201)
def crear_pago(cuerpo: NuevoPago, idempotency_key: str | None = Header(default=None),
               u: dict = Depends(auth.con_rol("servicio"))):
    """201 {id, estado: "pendiente"}.

    TODO (Gonzalo):
      - ejecutar_idempotente(idempotency_key, u["sub"], "/v1/pagos", cuerpo.model_dump(), hacer)
      - hacer(c): INSERT into pagos with creador = u["sub"], estado 'pendiente', paso 'cargo'.
      - Do NOT call the Banco here.
      - Should pagador_iban == cobrador_iban be a 400? Decide and write it in DESIGN.md.
    """
    pendiente_de_hacer("POST /v1/pagos")


@router.get("/pagos/{pago_id}")
def leer_pago(pago_id: str, u: dict = Depends(auth.usuario_actual)):
    """200 with the payment and its public estado.

    TODO (Gonzalo):
      - 404 if it does not exist.
      - 403 unless u["sub"] == creador or u["rol"] == "inspector" (DESIGN.md, D6).
      - Do not return the internal columns (paso, lease_*, proximo, intentos).
    """
    pendiente_de_hacer("GET /v1/pagos/{id}")


@router.post("/pagos/{pago_id}/reembolso", status_code=201)
def reembolsar(pago_id: str, idempotency_key: str | None = Header(default=None),
               u: dict = Depends(auth.con_rol("servicio"))):
    """201 {id, estado}. Full refund only.

    TODO (Gonzalo):
      - Idempotent with ejecutar_idempotente (body: {"pago": pago_id}).
      - 404 if missing, 403 if u["sub"] != creador.
      - 409 unless estado == 'completado' and paso == 'fin'.
      - Otherwise UPDATE paso = 'reembolso_cargo', proximo = 0. The worker does the rest.
    """
    pendiente_de_hacer("POST /v1/pagos/{id}/reembolso")


@router.get("/analitica/pagos")
def analitica(u: dict = Depends(auth.con_rol("inspector"))):
    """S12: batch computation over our data. Extra route; the contract allows adding routes."""
    return informes.analitica()
