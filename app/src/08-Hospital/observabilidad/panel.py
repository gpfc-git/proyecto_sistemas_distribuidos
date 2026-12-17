"""Panel privado. Lee observaciones y consulta las dos replicas cada dos segundos."""
import asyncio
import math
import os
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from . import registro, demostracion

OBJETIVOS = dict(item.split("=", 1) for item in os.environ.get(
    "OBS_REPLICAS", "api-1=http://127.0.0.1:18081,api-2=http://127.0.0.1:18082").split(","))
SIMULADO = os.environ.get("OBS_SIMULADO", "true").lower() == "true"
historial = deque(maxlen=900)
estado = {"replicas": [], "ts": None}
anteriores = {}
demo = {"estado": "lista", "paso": "Demostración de laboratorio disponible"}
tarea_demo = None


async def actualizar(client):
    replicas = []
    for nombre, url in OBJETIVOS.items():
        inicio = time.perf_counter()
        fila = {"replica": nombre, "estado": "sin_conexion", "p99_ms": None,
                "rps": None, "errores_5xx": None, "peticiones": None}
        try:
            salud, metricas = await asyncio.gather(
                client.get(url + "/salud/listo"), client.get(url + "/metricas"))
            salud.raise_for_status()
            metricas.raise_for_status()
            m, s = metricas.json(), salud.json()
            if s.get("estado") != "listo":
                raise ValueError("Replica no lista")
            for campo in ("peticiones", "errores_5xx", "p99_ms", "segundos_activo"):
                if not isinstance(m.get(campo), (int, float)) or not math.isfinite(m[campo]) or m[campo] < 0:
                    raise ValueError("Metrica no valida")
            ahora = time.time()
            anterior = anteriores.get(nombre)
            rps = None
            if anterior and m["segundos_activo"] >= anterior[2] and m["peticiones"] >= anterior[1]:
                rps = round((m["peticiones"] - anterior[1]) / max(ahora-anterior[0], .001), 2)
            anteriores[nombre] = (ahora, m["peticiones"], m["segundos_activo"])
            dependencias = s.get("dependencias", {})
            abierto = any(v != "cerrado" for v in dependencias.values())
            fila.update(estado="degradado" if abierto else "listo", rps=rps,
                        p99_ms=m["p99_ms"], errores_5xx=m["errores_5xx"],
                        peticiones=m["peticiones"], dependencias=dependencias,
                        eventos_pendientes=m.get("eventos_pendientes"))
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            anteriores.pop(nombre, None)
        fila["sonda_ms"] = round((time.perf_counter()-inicio)*1000, 1)
        replicas.append(fila)
        historial.append({"ts": time.time(), **fila})
    estado.update(replicas=replicas, ts=time.time())


@asynccontextmanager
async def vida(app):
    async def vigilar():
        async with httpx.AsyncClient(timeout=1.5, follow_redirects=False) as client:
            while True:
                await actualizar(client)
                await asyncio.sleep(2)
    tarea = asyncio.create_task(vigilar())
    yield
    if tarea_demo and not tarea_demo.done():
        tarea_demo.cancel()
        try:
            await tarea_demo
        except asyncio.CancelledError:
            pass
    tarea.cancel()
    try:
        await tarea
    except asyncio.CancelledError:
        pass


app = FastAPI(title="Ciudad critica · Hospital", lifespan=vida, docs_url=None, redoc_url=None)


@app.middleware("http")
async def privado(request: Request, call_next):
    # Solo se publica en loopback. Ademas, evita DNS rebinding desde otros sitios.
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1", "testserver"}:
        return JSONResponse({"error": "host_no_permitido"}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; object-src 'none'")
    return response


def ocupacion():
    ruta = os.environ.get("DB_RUTA", "/data/servicio.db")
    try:
        with sqlite3.connect("file:" + ruta + "?mode=ro", uri=True, timeout=.5) as c:
            camas = [{"cama": f[0], "planta": f[1], "ocupada": bool(f[2])}
                     for f in c.execute("SELECT id_cama,planta,paciente IS NOT NULL FROM camas ORDER BY id_cama")]
            pendientes = c.execute("SELECT COUNT(*) FROM ingresos WHERE cobertura='pendiente'").fetchone()[0]
        return {"camas": camas, "coberturas_pendientes": pendientes}
    except sqlite3.Error:
        return None


@app.get("/api/estado")
def foto():
    try:
        peticiones, registro_ok = registro.ultimas(), True
    except (OSError, sqlite3.Error):
        peticiones, registro_ok = [], False
    return {**estado, "simulado": SIMULADO, "registro_ok": registro_ok,
            "peticiones": peticiones, "historial": list(historial), "hospital": ocupacion(),
            "demo": dict(demo), "demo_disponible": SIMULADO and os.environ.get("LABORATORIO_HOSPITAL") == "1",
            "intervalo_segundos": 2, "retencion_peticiones": registro.MAX_FILAS}



@app.post("/api/demostracion", status_code=202)
async def iniciar_demo(request: Request):
    global tarea_demo
    if not SIMULADO or os.environ.get("LABORATORIO_HOSPITAL") != "1":
        return JSONResponse({"error": "solo_laboratorio"}, status_code=403)
    origen = request.headers.get("origin")
    if origen != str(request.base_url).rstrip("/") or request.headers.get("content-type", "").split(";")[0] != "application/json":
        return JSONResponse({"error": "origen_no_permitido"}, status_code=403)
    if tarea_demo and not tarea_demo.done():
        return JSONResponse({"error": "demostracion_en_curso"}, status_code=409)
    async def recorrer():
        try:
            await demostracion.ejecutar(demo)
        except Exception:
            demo.update(estado="error", paso="La demostración no terminó. Revisa las peticiones y las camas antes de repetir.")
    demo.update(estado="ejecutando", paso="Iniciando recorrido de laboratorio")
    tarea_demo = asyncio.create_task(recorrer())
    return {"estado": "iniciada"}

app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ciudad")
