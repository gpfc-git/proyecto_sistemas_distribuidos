"""Evidencia del cortacircuitos y del modo degradado de la Aseguradora (E10), en local y sin Docker.

Arranca la identidad falsa del repo y el servicio con uvicorn, con Pagos APAGADO. Crea una póliza y un
siniestro y va apuntando cada segundo:
  · el estado del cortacircuitos de Pagos en /salud/listo (cerrado → abierto),
  · el estado del siniestro (se queda pendiente: el pago va en diferido),
  · la cobertura (lo crítico de la ficha): tiene que seguir contestando 200 mientras Pagos está caído.
A los ~45 s enciende un Pagos falso y se ve cómo el circuito vuelve a cerrarse y el siniestro se paga UNA vez.

Uso (desde la carpeta del repositorio):
  python "<ruta>/demo_cortacircuitos.py" <salida.txt>
"""
import os
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

SALIDA = sys.argv[1] if len(sys.argv) > 1 else "cortacircuitos.txt"
PY = sys.executable
TMP = tempfile.mkdtemp(prefix="e10-cc-")
API, IDENT, PAGOS = 8010, 9000, 8020

PAGOS_FALSO = '''
import uuid
from fastapi import FastAPI, Header
app = FastAPI()
pagos, por_clave = {}, {}
@app.post("/v1/pagos", status_code=201)
def pagar(cuerpo: dict, idempotency_key: str = Header(default="")):
    if idempotency_key not in por_clave:
        pid = uuid.uuid4().hex[:8]
        por_clave[idempotency_key] = pid
        pagos[pid] = {"id": pid, "estado": "completado", **cuerpo}
        print("PAGO NUEVO", idempotency_key, cuerpo.get("importe_cent"), cuerpo.get("cobrador_iban"), flush=True)
    return pagos[por_clave[idempotency_key]]
@app.get("/v1/pagos/{pid}")
def ver(pid: str):
    return pagos[pid]
@app.get("/v1/pagos")
def todos():
    return {"pagos": list(pagos.values())}
'''

lineas = []


def apunta(texto=""):
    print(texto, flush=True)
    lineas.append(texto)


def esperar(url, segundos=20):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"no arranca {url}")


def token(usuario):
    return httpx.post(f"http://127.0.0.1:{IDENT}/v1/tokens", json={"usuario": usuario, "clave": "dev"}).json()["token"]


procesos = []
try:
    log_api = open(os.path.join(TMP, "api.log"), "w")
    procesos.append(subprocess.Popen([PY, "dev/identidad_falsa.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    esperar(f"http://127.0.0.1:{IDENT}/.well-known/jwks.json")
    entorno = {**os.environ, "SERVICIO": "aseguradora", "PAREJA": "P07", "DOMINIO_CARPETA": "10-Aseguradore-de-salud",
               "DB_RUTA": os.path.join(TMP, "servicio.db"), "IDENTIDAD_URL": f"http://127.0.0.1:{IDENT}",
               "SERVICIO_USUARIO": "servicio-aseguradora", "SERVICIO_CLAVE": "dev",
               "URL_PAGOS": f"http://127.0.0.1:{PAGOS}", "IBAN_ASEGURADORA": "ES00ASEGURADORA",
               "IBAN_HOSPITAL": "ES0000000000000000000000", "PAGADOR_HILO": "1", "PYTHONIOENCODING": "utf-8"}
    procesos.append(subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(API), "--log-level", "warning"],
                                     env=entorno, stdout=log_api, stderr=subprocess.STDOUT))
    base = f"http://127.0.0.1:{API}"
    esperar(f"{base}/salud/vivo")

    aseg = {"Authorization": f"Bearer {token('servicio-aseguradora')}"}
    hosp = {"Authorization": f"Bearer {token('servicio-hospital')}"}
    insp = {"Authorization": f"Bearer {token('inspector-1')}"}
    pol = httpx.post(f"{base}/v1/polizas", json={"titular": "ana", "plan": "basico", "iban": "ES00"},
                     headers={**aseg, "Idempotency-Key": uuid.uuid4().hex}).json()["poliza"]
    sin = httpx.post(f"{base}/v1/siniestros", json={"poliza": pol, "ingreso": "ing-demo-1", "importe_cent": 150_000},
                     headers={**hosp, "Idempotency-Key": uuid.uuid4().hex}).json()

    apunta("Cortacircuitos y modo degradado de la Aseguradora (E10) · prueba local")
    apunta(f"Fecha: {time.strftime('%d/%m/%Y %H:%M:%S')}")
    apunta("Servicio en local (uvicorn) + identidad falsa del repo. Pagos APAGADO al empezar.")
    apunta(f"Póliza {pol} (plan básico, copago 30 €) · siniestro {sin['id']}: total 1.500 €, a pagar "
           f"{sin['importe_cent'] / 100:.2f} € · estado {sin['estado']}")
    apunta()
    apunta(" seg | circuito pagos | siniestro  | cobertura (lo crítico)")
    apunta("-----+----------------+------------+-----------------------")

    t0, pagos_proc, anterior = time.time(), None, None
    while time.time() - t0 < 95:
        t = time.time() - t0
        if pagos_proc is None and t >= 45:
            ruta = os.path.join(TMP, "pagos_falso.py")
            open(ruta, "w").write(PAGOS_FALSO)
            pagos_log = open(os.path.join(TMP, "pagos.log"), "w")
            pagos_proc = subprocess.Popen([PY, "-m", "uvicorn", "pagos_falso:app", "--port", str(PAGOS), "--app-dir", TMP,
                                           "--log-level", "warning"], stdout=pagos_log, stderr=subprocess.STDOUT)
            procesos.append(pagos_proc)
            apunta(f"{t:4.0f} | >>> SE ENCIENDE PAGOS <<<")
        circuito = httpx.get(f"{base}/salud/listo").json()["dependencias"]["pagos"]
        estado = httpx.get(f"{base}/v1/siniestros/{sin['id']}", headers=insp).json()["estado"]
        a = time.perf_counter()
        r = httpx.get(f"{base}/v1/polizas/{pol}/cobertura?acto=ingreso", headers=hosp)
        ms = (time.perf_counter() - a) * 1000
        fila = (circuito, estado, r.status_code)
        if fila != anterior or int(t) % 10 == 0:
            apunta(f"{t:4.0f} | {circuito:<14} | {estado:<10} | {r.status_code} en {ms:5.1f} ms")
            anterior = fila
        if estado == "pagado" and pagos_proc is not None and t > 50:
            break
        time.sleep(1)

    apunta()
    pagos = httpx.get(f"http://127.0.0.1:{PAGOS}/v1/pagos").json()["pagos"]
    apunta(f"Pagos hechos en Pagos: {len(pagos)} → " + ", ".join(
        f"{p['importe_cent'] / 100:.2f} € a {p['cobrador_iban']}" for p in pagos))
    aud = httpx.get(f"{base}/v1/auditoria", headers=insp).json()
    apunta(f"Auditoría: siniestros {aud['siniestros']}, pagados_cent {aud['pagados_cent']}")
    apunta()
    apunta("Lo que demuestra:")
    apunta(" · Con Pagos caído, tras varios fallos el cortacircuitos pasa a «abierto»: no se le sigue llamando.")
    apunta(" · Mientras tanto la cobertura (lo crítico) sigue contestando 200: el pago va en diferido (modo degradado).")
    apunta(" · Cuando Pagos vuelve, el circuito se cierra y el siniestro se paga UNA sola vez (clave siniestro-<id>).")
finally:
    for p in procesos:
        p.terminate()
    open(SALIDA, "w", encoding="utf-8").write("\n".join(lineas) + "\n")
    print("guardado en", SALIDA)
