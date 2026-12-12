"""Eventos que nos llegan del Hospital: ingreso.creado y alta.medica. Dueño: Iván.

/v1/eventos es común (app/main.py): llega aquí con cualquier token de rol servicio o inspector y no nos dice
quién lo manda. Por eso los datos se comprueban AQUÍ, en la frontera, igual que en POST /v1/siniestros:
  · origen tiene que ser «hospital»;
  · los datos tienen que cumplir el contrato (póliza, ingreso, importe entero entre 0 y 100.000.000 céntimos,
    IBAN de como mucho 34 caracteres).
Un evento que no cumple se DESCARTA y se anota en el registro, pero sin lanzar excepción: si diera error,
la transacción se desharía, el evento no quedaría registrado y el Hospital lo reenviaría para siempre.
Aunque un evento falso pase estos filtros, no puede desviar dinero: el pagador solo paga a IBAN autorizados.
"""
import logging

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import seguridad, siniestros

log = logging.getLogger("eventos_entrada")

ESQUEMA = ""


class AltaMedica(BaseModel):
    """Datos de alta.medica (acuerdo con el Hospital, E08). strict: «mil» o 10.5 no se convierten."""
    model_config = ConfigDict(strict=True)
    poliza: str = Field(min_length=1, max_length=200)
    ingreso: str = Field(min_length=1, max_length=200)
    importe_cent: int = Field(ge=0, le=100_000_000)
    iban_hospital: str | None = Field(default=None, min_length=1, max_length=34)


def procesar(c, evento: dict) -> None:
    """Se llama una vez por id de evento, dentro de una transacción."""
    if evento.get("tipo") != "alta.medica":
        return                                        # ingreso.creado: de momento no hace nada
    if evento.get("origen") != "hospital":
        seguridad.anotar("evento_descartado", None, f"{evento.get('id')}: origen {evento.get('origen')!r}", c)
        return
    try:
        d = AltaMedica.model_validate(evento.get("datos"))
    except ValidationError as e:
        seguridad.anotar("evento_descartado", None, f"{evento.get('id')}: datos no válidos "
                         f"({[x.get('loc') for x in e.errors()[:3]]})", c)
        return
    siniestros.crear(c, d.poliza, d.ingreso, d.importe_cent, iban_hospital=d.iban_hospital)
