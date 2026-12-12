"""Eventos que nos llegan del Hospital: ingreso.creado y alta.medica. Dueño: Iván."""


from . import siniestros

ESQUEMA = ""

def procesar(c, evento: dict) -> None:
    """Se llama una vez por id de evento, dentro de una transacción."""
    if evento["tipo"] == "alta.medica":
        d = evento["datos"]
        siniestros.crear(c, d["poliza"], d["ingreso"], d["importe_cent"], iban_hospital=d.get("iban_hospital"))


