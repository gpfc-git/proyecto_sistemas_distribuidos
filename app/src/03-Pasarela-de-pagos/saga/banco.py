"""El único sitio que habla con el Banco.

Convierte una respuesta HTTP en uno de cinco resultados, para que saga/motor.py nunca mire códigos.
Las llamadas pasan por app.comun.cliente.llamar() (plazo de 2 s, reintentos, circuit breaker),
siempre con clave=modelo.clave_banco(pago_id, paso).

Contrato del Banco: docs/contratos/P04_banco.openapi.yaml
  POST /v1/cargos {iban, importe_cent, pago}  201 | 409 sin saldo | 404 no existe la cuenta | 400 entrada no válida
  POST /v1/abonos {iban, importe_cent, pago}  201 | 404 no existe la cuenta | 400 entrada no válida
En los dos, 409 {"error": "clave_reutilizada"} = misma Idempotency-Key con otro cuerpo (app/comun/idempotencia.py).
Un 404/400 solo es definitivo con el cuerpo de error del contrato ({error, detalle}): uno sin él viene de una ruta
que no existe ({"detail": "Not Found"}) o de un proxy (HTML), no de la cuenta, y se reintenta.
"""
from enum import Enum

from app.comun import cliente

from ..core import modelo


def __llamar(ruta: str, pago_id: str, paso: str, iban: str, importe_cent: int) -> "Resultado":
    """Llamada al Banco con Idempotency-Key = modelo.clave_banco(pago_id, paso)."""

    try:
        respuesta = cliente.llamar("banco", "POST", ruta, json={"iban": iban, "importe_cent": importe_cent, "pago": pago_id},
                                   clave=modelo.clave_banco(pago_id, paso))
    except Exception:
        return Resultado.DUDA
    if respuesta.is_success:
        return Resultado.HECHO
    if respuesta.status_code == 409 and "clave_reutilizada" in respuesta.text:
        return Resultado.CONFLICTO
    if respuesta.status_code == 409 and ruta == "/v1/cargos":
        return Resultado.SIN_SALDO
    if respuesta.status_code in (400, 404) and __es_error_del_banco(respuesta):   # nunca lo hará y no ha movido dinero
        return Resultado.NO_EXISTE
    return Resultado.DUDA   # 5xx, 429, un 409 en un abono (p. ej. sin_cargo_previo)...: reintentar con la misma clave


def __es_error_del_banco(respuesta) -> bool:
    """El cuerpo lo ha escrito el Banco (Error del contrato, con "error"), no un proxy ni una ruta inexistente."""
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return False
    return isinstance(cuerpo, dict) and "error" in cuerpo


class Resultado(Enum):
    HECHO = "hecho"              # 2xx: el Banco lo hizo (o ya lo había hecho con esta clave)
    SIN_SALDO = "sin_saldo"      # 409 en un cargo
    NO_EXISTE = "no_existe"      # 404 (la cuenta no existe) o 400 (entrada no válida, en cualquier campo)
    CONFLICTO = "clave_reutilizada"  # 409: el Banco ya hizo algo con esta clave y otro cuerpo (solo tras restaurar, D8): revisar a mano
    DUDA = "duda"                # timeout, 5xx, 429, circuito abierto: NO lo sabemos -> reintentar con la misma clave


def cargar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """Cargo de dinero a la cuenta del Banco. Devuelve un Resultado."""
    return __llamar("/v1/cargos", pago_id, paso, iban, importe_cent)


def abonar(pago_id: str, paso: str, iban: str, importe_cent: int) -> Resultado:
    """Abono de dinero a la cuenta del Banco. Devuelve un Resultado."""
    return __llamar("/v1/abonos", pago_id, paso, iban, importe_cent)
