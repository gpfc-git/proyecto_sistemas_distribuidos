"""Analítica (hito S12): GET /v1/analitica/siniestralidad. Dueño: Iván."""


import time

from fastapi import APIRouter, Depends

from app.comun.db import lectura

from . import polizas, seguridad
from . import documentacion as doc

router = APIRouter(prefix="/v1")

SIN_POLIZA = "sin_poliza"

def _vacio() -> dict: 
    return {
        "polizas": 0,
        "siniestros": 0,
        "por_estado": {}, 
        "total_cent": 0,
        "copago_cent": 0,
        "pagados_cent": 0
    }
    

def calcular(c) -> dict:
    """Todo el cálculo, sin HTTP, para poder probarlo directamente."""
    planes = {plan: _vacio() for plan in polizas.PLANES}
    
    for plan, n in c.execute("SELECT plan, COUNT(*) FROM polizas GROUP BY plan"):
        planes.setdefault(plan, _vacio())["polizas"] = n
        
    filas = c.execute(""" SELECT COALESCE(p.plan, ?) AS plan, s.estado, COUNT(*) AS n, 
                      SUM(s.total_cent), SUM(s.copago_cent), 
                      SUM(CASE WHEN s.estado = 'pagado' THEN s.importe_cent ELSE 0 END) 
                      FROM siniestros s LEFT JOIN polizas p ON p.id = s.poliza GROUP BY 1, 2""", (SIN_POLIZA,))
    
    for plan, estado, n, total_cent, copago_cent, pagados_cent in filas:
        g = planes.setdefault(plan, _vacio())
        g["siniestros"] += n
        g["por_estado"][estado] = n
        g["total_cent"] += total_cent or 0
        g["copago_cent"] += copago_cent or 0
        g["pagados_cent"] += pagados_cent or 0
        
    for g in planes.values():
        g["frecuencia"] = round(g["siniestros"] / g["polizas"], 4) if g["polizas"] else None
        g["importe_medio_cent"] = round(g["total_cent"] / g["siniestros"]) if g["siniestros"] else 0
        
    totales = {k: sum(g[k] for g in planes.values())
            for k in ("polizas", "siniestros", "total_cent", "copago_cent", "pagados_cent")}
        
    return {"planes": planes, "totales": totales}

CACHE_S = 5.0          # recorre las dos tablas enteras: bajo carga, como mucho una vez cada 5 s por réplica
_cache = {"hasta": 0.0, "valor": None}


@router.get("/analitica/siniestralidad", tags=[doc.INSPECTOR], summary="Siniestralidad por plan",
            description="Pólizas, siniestros por estado, total, copago y pagado por plan. Lo pagado cuadra con /v1/auditoria.",
            responses=doc.respuestas(401, 403, 429))
def siniestralidad(u: dict = Depends(seguridad.solo(seguridad.es_inspector))):
    """Solo el inspector: es información de negocio, no la necesita ningún otro servicio."""
    ahora = time.monotonic()
    if _cache["valor"] is None or ahora >= _cache["hasta"]:
        with lectura() as c:
            _cache.update(valor=calcular(c), hasta=ahora + CACHE_S)
    return _cache["valor"]
    