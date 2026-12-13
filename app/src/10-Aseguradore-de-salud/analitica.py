"""Analítica (hito S12): GET /v1/analitica/siniestralidad. Dueño: Iván."""


from fastapi import APIRouter, Depends

from app.comun import auth
from app.comun.db import lectura

from . import polizas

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

@router.get("/analitica/siniestralidad")
def siniestralidad(u: dict = Depends(auth.con_rol("inspector", "servicio"))):
    with lectura() as c: 
        return calcular(c)
    