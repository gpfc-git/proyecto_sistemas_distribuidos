"""Nuestros endpoints HTTP. RESPONSABLE: Gonzalo.

La API nunca llama al Banco. Guarda lo pedido y responde; el worker de la saga
(saga/motor.py, Pablo) hace la parte del dinero. Ver DESIGN.md, decisión D1.

Toda ruta aún sin escribir responde 501, así /docs ya muestra el contrato completo.
"""
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth

from . import informes

router = APIRouter(prefix="/v1")


def pendiente_de_hacer(que: str):
    raise HTTPException(501, {"error": "sin_implementar", "detalle": que})


class NuevoPago(BaseModel):
    """Cuerpo de POST /v1/pagos, copiado del contrato (additionalProperties: false)."""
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
      - hacer(c): INSERT en pagos con creador = u["sub"], estado 'pendiente', paso 'cargo'.
      - NO llamar al Banco aquí.
      - ¿pagador_iban == cobrador_iban debería ser un 400? Decidirlo y escribirlo en DESIGN.md.
    """
    pendiente_de_hacer("POST /v1/pagos")


@router.get("/pagos/{pago_id}")
def leer_pago(pago_id: str, u: dict = Depends(auth.usuario_actual)):
    """200 con el pago y su estado público.

    TODO (Gonzalo):
      - 404 si no existe.
      - 403 salvo que u["sub"] == creador o u["rol"] == "inspector" (DESIGN.md, D6).
      - No devolver las columnas internas (paso, lease_*, proximo, intentos).
    """
    pendiente_de_hacer("GET /v1/pagos/{id}")


@router.post("/pagos/{pago_id}/reembolso", status_code=201)
def reembolsar(pago_id: str, idempotency_key: str | None = Header(default=None),
               u: dict = Depends(auth.con_rol("servicio"))):
    """201 {id, estado}. Solo reembolso completo.

    TODO (Gonzalo):
      - Idempotente con ejecutar_idempotente (cuerpo: {"pago": pago_id}).
      - 404 si no existe, 403 si u["sub"] != creador.
      - 409 salvo que estado == 'completado' y paso == 'fin'.
      - Si no, UPDATE paso = 'reembolso_cargo', proximo = 0. El worker hace el resto.
    """
    pendiente_de_hacer("POST /v1/pagos/{id}/reembolso")


@router.get("/analitica/pagos")
def analitica(u: dict = Depends(auth.con_rol("inspector"))):
    """S12: cálculo por lotes sobre nuestros datos. Ruta extra; el contrato permite añadir rutas."""
    return informes.analitica()
