"""Dominio de la Aseguradora (E10 / P07). Solo une las piezas."""

from fastapi import APIRouter

from app.comun import eventos

from . import alertas, analitica, api_docs, eventos_entrada, pagador, panel, polizas, seguridad, siniestros

DEPENDENCIAS = ["pagos", "identidad"]

ESQUEMA = polizas.ESQUEMA + siniestros.ESQUEMA + eventos_entrada.ESQUEMA + seguridad.ESQUEMA

router = APIRouter()
for _m in (polizas, siniestros, analitica, seguridad, alertas, panel, api_docs):
    router.include_router(_m.router)

def auditoria(c) -> dict:
    return {**polizas.auditoria(c), **siniestros.auditoria(c), **seguridad.auditoria(c),
            "eventos_pendientes": eventos.pendientes()}

def al_recibir_evento(c, evento: dict) -> None:
    """Se llama una vez por id de evento, dentro de una transacción."""
    eventos_entrada.procesar(c, evento)
    
pagador.arrancar()  # arrancamos el hilo de pago de siniestros
alertas.arrancar()  # y el vigilante de alertas (R4)