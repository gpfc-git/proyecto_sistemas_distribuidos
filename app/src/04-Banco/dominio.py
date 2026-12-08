from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/v1")
DEPENDENCIAS = ["identidad", "hacienda", "notificaciones"]
# TODO (sprint 1): Definir la tabla de cuentas y sus restricciones.
# TODO (sprint 2): Añadir el historial de movimientos por cuenta.
ESQUEMA = ""

Texto = Annotated[str, Field(min_length=1, max_length=200)]
Centimos = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Cuerpo(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AltaCuenta(Cuerpo):
    titular: Texto


class Deposito(Cuerpo):
    iban: Texto
    importe_cent: Centimos


class Transferencia(Cuerpo):
    origen: Texto
    destino: Texto
    importe_cent: Centimos


class MovimientoPago(Cuerpo):
    iban: Texto
    importe_cent: Centimos
    pago: Texto


RESPUESTA_PENDIENTE = {501: {"description": "Operación pendiente"}}


def pendiente(sprint: int):
    raise HTTPException(
        501, {"error": "pendiente_fase_1", "detalle": f"Operación pendiente del sprint {sprint}"}
    )


@router.post("/cuentas", status_code=201, responses=RESPUESTA_PENDIENTE)
def crear_cuenta(cuerpo: AltaCuenta):
    # TODO (sprint 1): Restringir el alta al rol servicio y crear la cuenta a cero con Idempotency-Key.
    pendiente(1)


@router.get("/cuentas/{iban}", responses=RESPUESTA_PENDIENTE)
def consultar_cuenta(iban: str):
    # TODO (sprint 1): Leer la cuenta por IBAN y limitar el acceso al titular o inspector.
    # TODO (sprint 2): Incluir los últimos movimientos del titular.
    pendiente(1)


# TODO (sprint 2): Guardar cambios y eventos de salida en la misma transacción idempotente.
@router.post("/depositos", status_code=201, responses=RESPUESTA_PENDIENTE)
def depositar(cuerpo: Deposito):
    # TODO (sprint 2): Autorizar a servicio o inspector y registrar el depósito junto con el saldo.
    pendiente(2)


@router.post("/transferencias", status_code=201, responses=RESPUESTA_PENDIENTE)
def transferir(cuerpo: Transferencia):
    # TODO (sprint 2): Comprobar la titularidad del origen y devolver 409 si falta saldo.
    # El cargo en origen y el abono en destino deben quedar en la misma transacción.
    pendiente(2)


@router.post("/cargos", status_code=201, responses=RESPUESTA_PENDIENTE)
@router.post("/abonos", status_code=201, responses=RESPUESTA_PENDIENTE)
def movimiento_de_pago(cuerpo: MovimientoPago):
    # TODO (sprint 2): Confirmar el sub de Pagos y enlazar el cargo y el abono mediante pago.
    # Contabilizar los céntimos pendientes de abono para que cuadren entre ambas peticiones.
    pendiente(2)


def auditoria(conexion) -> dict:
    # TODO (sprint 2): Calcular cuentas, suma de saldos, céntimos depositados y número de transferencias.
    pendiente(2)


def al_recibir_evento(conexion, evento: dict):
    """La ficha del Banco no declara eventos consumidos."""
    pass
