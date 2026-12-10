"""El único sitio que habla con el Banco. RESPONSABLE: Pablo.

Convierte una respuesta HTTP en uno de cuatro resultados, para que saga/motor.py nunca mire códigos.
Las llamadas pasan por app.comun.cliente.llamar() (plazo de 2 s, reintentos, circuit breaker),
siempre con clave=modelo.clave_banco(pago_id, paso).

Contrato del Banco: docs/contratos/P04_banco.openapi.yaml
  POST /v1/cargos {iban, importe_cent, pago}  201 | 409 sin saldo | 404 no existe la cuenta
  POST /v1/abonos {iban, importe_cent, pago}  201 | 404 no existe la cuenta
"""
from enum import Enum


class Resultado(Enum):
    HECHO = "hecho"              # 2xx: el Banco lo hizo (o ya lo había hecho con esta clave)
    SIN_SALDO = "sin_saldo"      # 409 en un cargo
    NO_EXISTE = "no_existe"      # 404: la cuenta no existe
    DUDA = "duda"                # timeout, 5xx, 429, circuito abierto: NO lo sabemos -> reintentar con la misma clave


def cargar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """TODO (Pablo)"""
    raise NotImplementedError


def abonar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """TODO (Pablo)"""
    raise NotImplementedError
