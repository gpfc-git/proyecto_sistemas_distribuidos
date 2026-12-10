"""The only place that talks to the Banco. OWNER: Pablo.

Turns an HTTP answer into one of four outcomes, so saga/motor.py never looks at status codes.
Calls go through app.comun.cliente.llamar() (2 s deadline, retries, circuit breaker),
always with clave=modelo.clave_banco(pago_id, paso).

Banco contract: docs/contratos/P07_aseguradora.openapi.yaml (the files in docs/ are shuffled).
  POST /v1/cargos {iban, importe_cent, pago}  201 | 409 no balance | 404 no account
  POST /v1/abonos {iban, importe_cent, pago}  201 | 404 no account
"""
from enum import Enum


class Resultado(Enum):
    HECHO = "hecho"              # 2xx: the Banco did it (or had already done it with this key)
    SIN_SALDO = "sin_saldo"      # 409 on a cargo
    NO_EXISTE = "no_existe"      # 404: the account does not exist
    DUDA = "duda"                # timeout, 5xx, 429, open circuit: we do NOT know -> retry same key


def cargar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """TODO (Pablo)"""
    raise NotImplementedError


def abonar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """TODO (Pablo)"""
    raise NotImplementedError
