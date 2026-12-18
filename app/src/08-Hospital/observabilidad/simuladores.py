"""Dependencias ficticias para el laboratorio; nunca se conectan a equipos reales."""
import asyncio
import os

from fastapi import FastAPI, HTTPException, Response

app = FastAPI(title="Dependencias simuladas de Hospital")
MODO = os.environ.get("SIM_MODO", "normal")
if MODO not in {"normal", "sin_cobertura", "no_disponible", "lento"}:
    raise ValueError("SIM_MODO no reconocido")


@app.middleware("http")
async def marcar_simulacion(request, call_next):
    respuesta = await call_next(request)
    respuesta.headers["X-Hospital-Simulacion"] = "true"
    return respuesta


@app.get("/salud/listo")
def salud():
    return {"estado": "listo", "simulado": True, "modo": MODO}


@app.get("/v1/polizas/{poliza}/cobertura")
async def cobertura(poliza: str):
    if MODO == "no_disponible":
        raise HTTPException(503, "Aseguradora simulada no disponible")
    if MODO == "lento":
        await asyncio.sleep(3)
    if poliza != "poliza-demo":
        raise HTTPException(404, "Poliza ficticia no encontrada")
    return {"cubierto": MODO != "sin_cobertura", "simulado": True}


@app.post("/v1/eventos")
def evento(datos: dict, response: Response):
    if not all(c in datos for c in ("id", "tipo", "origen", "datos")):
        raise HTTPException(400, "Faltan campos del evento")
    response.status_code = 200
    return {"estado": "recibido", "simulado": True}


@app.post("/v1/notificaciones", status_code=201)
def aviso(datos: dict):
    # Este receptor permite probar transporte. No reproduce todo el contrato de E02.
    if not datos:
        raise HTTPException(400, "Aviso vacio")
    return {"id": "aviso-demo", "simulado": True}
