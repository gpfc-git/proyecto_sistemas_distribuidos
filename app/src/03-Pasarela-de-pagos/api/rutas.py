"""Nuestros endpoints HTTP. RESPONSABLE: Gonzalo.

La API nunca llama al Banco. Guarda lo pedido y responde; el worker de la saga
(saga/motor.py, Pablo) hace la parte del dinero. Ver DESIGN.md, decisión D1.

Toda ruta aún sin escribir responde 501, así /docs ya muestra el contrato completo.
"""
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth
from app.comun.idempotencia import ejecutar_idempotente

from ..core import modelo
from . import informes

router = APIRouter(prefix="/v1")


def pendiente_de_hacer(que: str):
    raise HTTPException(501, {"error": "sin_implementar", "detalle": que})


def quien(request: Request, *roles: str) -> dict:
    """Quién llama: token verificado (401) y, si se piden roles, uno de ellos (403)."""
    u = auth.usuario_actual(request.headers.get("Authorization", ""))
    if roles and u.get("rol") not in roles:
        raise HTTPException(403, {"error": "rol_no_permitido", "detalle": f"hace falta {', '.join(roles)}"})
    return u


class NuevoPago(BaseModel):
    """Cuerpo de POST /v1/pagos, copiado del contrato (additionalProperties: false)."""
    model_config = ConfigDict(extra="forbid")
    pagador_iban: str = Field(min_length=1, max_length=200)
    cobrador_iban: str = Field(min_length=1, max_length=200)
    importe_cent: int = Field(strict=True, ge=0, le=100_000_000)
    concepto: str = Field(min_length=1, max_length=200)


@router.post("/pagos", status_code=201)
def crear_pago(cuerpo: NuevoPago, request: Request):
    """201 {id, estado: "pendiente"}. No llama al Banco: el worker de la saga hace el cargo (D1)."""
    u = quien(request, "servicio")
    # Fuera de la clave, como el resto de validaciones: corregir y reintentar con la misma clave funciona (D12).
    if cuerpo.pagador_iban == cuerpo.cobrador_iban:
        raise HTTPException(400, {"error": "mismo_iban", "detalle": "pagador y cobrador no pueden ser la misma cuenta"})

    def hacer(c):
        pid = uuid.uuid4().hex[:12]
        c.execute("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto) "
                  "VALUES (?,?,?,?,?,?)",
                  (pid, u["sub"], cuerpo.pagador_iban, cuerpo.cobrador_iban, cuerpo.importe_cent, cuerpo.concepto))
        return {"id": pid, "estado": modelo.PENDIENTE}   # estado y paso: valores por defecto del ESQUEMA

    return ejecutar_idempotente(request.headers.get("Idempotency-Key"), u["sub"], "/v1/pagos",
                                cuerpo.model_dump(), hacer)


@router.get("/pagos/{pago_id}")
def leer_pago(pago_id: str, request: Request):
    """200 con el pago y su estado público.

    TODO (Gonzalo):
      - 404 si no existe.
      - 403 salvo que u["sub"] == creador o u["rol"] == "inspector" (DESIGN.md, D6).
      - No devolver las columnas internas (paso, lease_*, proximo, intentos).
    """
    u = quien(request)  # noqa: F841  (lo usará G2)
    pendiente_de_hacer("GET /v1/pagos/{id}")


@router.post("/pagos/{pago_id}/reembolso", status_code=201)
def reembolsar(pago_id: str, request: Request):
    """201 {id, estado}. Solo reembolso completo.

    TODO (Gonzalo):
      - Idempotente con ejecutar_idempotente (cuerpo: {"pago": pago_id}).
      - 404 si no existe, 403 si u["sub"] != creador.
      - 409 salvo que estado == 'completado' y paso == 'fin'.
      - Si no, UPDATE paso = 'reembolso_cargo', proximo = 0. El worker hace el resto.
    """
    u = quien(request, "servicio")  # noqa: F841  (lo usará G3)
    pendiente_de_hacer("POST /v1/pagos/{id}/reembolso")


@router.get("/analitica/pagos")
def analitica(request: Request):
    """S12: cálculo por lotes sobre nuestros datos. Ruta extra; el contrato permite añadir rutas."""
    quien(request, "inspector")
    return informes.analitica()
