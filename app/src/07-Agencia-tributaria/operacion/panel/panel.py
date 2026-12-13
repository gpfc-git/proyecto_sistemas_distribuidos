"""Panel RED del equipo e07 (Hacienda P05) · R4.

Qué hace, sin dependencias (solo la biblioteca estándar de Python):
  1. Lee el registro JSON de nginx (/registros/acceso.json): cada petición que entra a la ciudad.
     Con eso calcula RED de verdad, sumando las dos réplicas: Rate (pet/s), Errors (5xx) y Duration (p50/p99).
  2. Cada 2 s pregunta /salud/listo a cada réplica y al balanceador (como hace la sonda del profesor)
     y /metricas para ver los eventos pendientes de la outbox.
  3. Evalúa las alertas y, si salta o se resuelve una, escribe una línea JSON (nivel ALERTA) y,
     si hay ALERTA_WEBHOOK, la manda a Discord/Slack.
  4. Sirve la página en :8081 (/ = panel, /datos = JSON).
"""
import json
import os
import socket
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FICHERO = os.environ.get("REGISTRO", "/registros/acceso.json")
MAX_FICHERO = 50 * 1024 * 1024          # al pasar de 50 MB se vacía (nginx escribe en modo append)
VENTANA = 15 * 60                       # se guardan 15 min, segundo a segundo
WEBHOOK = os.environ.get("ALERTA_WEBHOOK", "")

# Umbrales de las alertas (se pueden cambiar por variables de entorno)
U_ERRORES = float(os.environ.get("ALERTA_ERRORES_PCT", "5"))     # % de 5xx en el último minuto
U_P99 = float(os.environ.get("ALERTA_P99_MS", "1000"))           # p99 del último minuto
U_SONDA = int(os.environ.get("ALERTA_SONDA_FALLOS", "3"))        # fallos seguidos de /salud/listo
N_REPLICAS = int(os.environ.get("REPLICAS", "2"))                # réplicas que esperamos ver

lock = threading.Lock()
segundos = {}            # segundo -> {"n","c2","c4","c429","c5","lat":[...],"rep":{ip:[n,5xx]}}
recientes = deque(maxlen=30)   # últimas peticiones con error (4xx/5xx) para buscarlas por id_peticion
salud = {"replicas": {}, "lb": None, "lb_fallos": 0, "pendientes": None, "dependencias": {}}
alertas = {}             # nombre -> {"desde": ts, "detalle": str}
historial = deque(maxlen=50)


def log(nivel, msg, **extra):
    print(json.dumps({"ts": round(time.time(), 3), "nivel": nivel, "servicio": "panel-e07", "msg": msg, **extra},
                     ensure_ascii=False), flush=True)


# ───────────── 1. registro de nginx
def cubeta(s):
    b = segundos.get(s)
    if b is None:
        b = segundos[s] = {"n": 0, "c2": 0, "c4": 0, "c429": 0, "c5": 0, "lat": [], "rep": {}}
    return b


def anotar(d):
    if str(d.get("ruta", "")).startswith("/salud"):
        return                                   # la salud (nuestra, del lb y de la sonda) no cuenta como tráfico
    s, c, ms = int(d["ts"]), int(d["codigo"]), float(d["ms"]) * 1000
    with lock:
        b = cubeta(s)
        b["n"] += 1
        b["lat"].append(ms)
        if c == 429:
            b["c429"] += 1
        elif c >= 500:
            b["c5"] += 1
        elif c >= 400:
            b["c4"] += 1
        else:
            b["c2"] += 1
        rep = (d.get("replica") or "-").split(",")[-1].strip() or "-"   # si nginx reintentó, la última
        if rep != "-" and ":" not in rep:
            rep = "ninguna viva"                 # nginx no encontró réplica sana (502)
        r = b["rep"].setdefault(rep, [0, 0])
        r[0] += 1
        r[1] += c >= 500
        if c >= 400 and c != 429:                # los 429 solo se cuentan: si no, tapan los errores de verdad
            recientes.appendleft({k: d.get(k) for k in ("ts", "metodo", "ruta", "codigo", "ms", "replica", "id_peticion")})


def leer_registro():
    pos, ino = 0, None
    while True:
        try:
            st = os.stat(FICHERO)
            if st.st_ino != ino or st.st_size < pos:
                ino, pos = st.st_ino, (st.st_size if ino is None else 0)   # al arrancar, desde el final
            if st.st_size > MAX_FICHERO:
                with open(FICHERO, "r+") as f:
                    f.truncate(0)
                pos = 0
                continue
            with open(FICHERO, "rb") as f:
                f.seek(pos)
                datos = f.read()
            corte = datos.rfind(b"\n") + 1               # solo líneas completas
            pos += corte
            for linea in datos[:corte].splitlines():
                try:
                    anotar(json.loads(linea))
                except (ValueError, KeyError):
                    pass
        except FileNotFoundError:
            pass
        except Exception as e:
            log("ERROR", "leyendo registro", detalle=str(e))
        with lock:
            viejo = int(time.time()) - VENTANA
            for s in [s for s in segundos if s < viejo]:
                del segundos[s]
        time.sleep(1)


# ───────────── 2. salud
def pedir(url, plazo=1.5):
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=plazo) as r:
            return r.status, json.loads(r.read() or b"{}"), (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as e:
        try:
            cuerpo = json.loads(e.read() or b"{}")
        except ValueError:
            cuerpo = {}
        return e.code, cuerpo, (time.perf_counter() - t0) * 1000
    except Exception as e:
        return 0, {"error": str(e)[:80]}, (time.perf_counter() - t0) * 1000


def vigilar_salud():
    while True:
        try:
            ips = sorted({a[4][0] for a in socket.getaddrinfo("api", 8000, proto=socket.IPPROTO_TCP)})
        except OSError:
            ips = []
        reps = {}
        for ip in ips:
            c, cuerpo, ms = pedir(f"http://{ip}:8000/salud/listo")
            reps[f"{ip}:8000"] = {"codigo": c, "ms": round(ms, 1)}
            if c == 200:
                salud["dependencias"] = cuerpo.get("dependencias", {})
        c, _, ms = pedir("http://lb/salud/listo")
        salud["replicas"] = reps
        salud["lb"] = {"codigo": c, "ms": round(ms, 1)}
        salud["lb_fallos"] = 0 if c == 200 else salud["lb_fallos"] + 1
        if ips:
            c, cuerpo, _ = pedir(f"http://{ips[0]}:8000/metricas")
            salud["pendientes"] = cuerpo.get("eventos_pendientes") if c == 200 else None
        evaluar_alertas()
        time.sleep(2)


# ───────────── 3. alertas
def resumen(desde, hasta):
    with lock:
        bs = [segundos[s] for s in range(desde, hasta) if s in segundos]
        lat = sorted(x for b in bs for x in b["lat"])
    tot = {k: sum(b[k] for b in bs) for k in ("n", "c2", "c4", "c429", "c5")}
    pct = lambda p: round(lat[min(len(lat) - 1, int(p * len(lat)))], 1) if lat else 0
    return tot | {"p50": pct(0.5), "p99": pct(0.99)}


INICIO = time.time()


def evaluar_alertas():
    if time.time() - INICIO < 40:
        return                                   # al arrancar todo a la vez, dejamos que las réplicas se pongan sanas
    ahora = int(time.time())
    m = resumen(ahora - 60, ahora)
    activas = {}
    atendidas = m["n"] - m["c429"]               # los 429 son protección, no cuentan en el % de errores
    if atendidas >= 20 and 100 * m["c5"] / atendidas > U_ERRORES:
        activas["errores_5xx"] = f"{100 * m['c5'] / atendidas:.1f} % de 5xx en el último minuto ({m['c5']}/{atendidas})"
    if m["n"] >= 20 and m["p99"] > U_P99:
        activas["latencia_p99"] = f"p99 {m['p99']:.0f} ms en el último minuto (umbral {U_P99:.0f} ms)"
    if salud["lb_fallos"] >= U_SONDA:
        activas["servicio_caido"] = f"/salud/listo por el balanceador falla {salud['lb_fallos']} veces seguidas"
    caidas = [r for r, v in salud["replicas"].items() if v["codigo"] != 200]
    if caidas:
        activas["replica_no_lista"] = "réplica sin responder 200: " + ", ".join(caidas)
    elif len(salud["replicas"]) < N_REPLICAS:
        activas["replica_no_lista"] = f"solo {len(salud['replicas'])} de {N_REPLICAS} réplicas en marcha"
    for nombre, detalle in activas.items():
        if nombre not in alertas:
            alertas[nombre] = {"desde": time.time(), "detalle": detalle}
            avisar("ALERTA", nombre, detalle)
        else:
            alertas[nombre]["detalle"] = detalle
    for nombre in [n for n in alertas if n not in activas]:
        dur = round(time.time() - alertas.pop(nombre)["desde"])
        avisar("RESUELTA", nombre, f"resuelta tras {dur} s")


def avisar(estado, nombre, detalle):
    log("ALERTA" if estado == "ALERTA" else "INFO", f"{estado} {nombre}", alerta=nombre, estado=estado, detalle=detalle)
    historial.appendleft({"ts": time.time(), "estado": estado, "alerta": nombre, "detalle": detalle})
    if WEBHOOK:
        texto = f"{'🚨' if estado == 'ALERTA' else '✅'} Hacienda e07 · {estado} {nombre}: {detalle}"
        threading.Thread(target=_webhook, args=(texto,), daemon=True).start()


def _webhook(texto):
    try:
        req = urllib.request.Request(WEBHOOK, json.dumps({"content": texto, "text": texto}).encode(),
                                     {"Content-Type": "application/json", "User-Agent": "panel-e07"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception as e:
        log("ERROR", "webhook", detalle=str(e)[:120])


# ───────────── 4. web
def datos(minutos=5):
    ahora = int(time.time())
    desde = ahora - minutos * 60
    serie = []
    with lock:
        for s in range(desde, ahora):
            b = segundos.get(s)
            if b:
                lat = sorted(b["lat"])
                p = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 1) if lat else 0
                serie.append([s, b["n"], b["c2"], b["c4"], b["c429"], b["c5"], p(0.5), p(0.99),
                              {k: v[:] for k, v in b["rep"].items()}])
            else:
                serie.append([s, 0, 0, 0, 0, 0, None, None, {}])
        err = list(recientes)
    return {"ahora": ahora, "serie": serie, "minuto": resumen(ahora - 60, ahora), "salud": salud,
            "alertas": alertas, "historial": list(historial), "errores_recientes": err,
            "umbrales": {"errores_pct": U_ERRORES, "p99_ms": U_P99, "sonda_fallos": U_SONDA}}


PAGINA = open(os.path.join(os.path.dirname(__file__), "panel.html"), "rb").read()


class Web(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/datos"):
            minutos = 15 if "15" in self.path else 5
            cuerpo, tipo = json.dumps(datos(minutos)).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            cuerpo, tipo = PAGINA, "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=leer_registro, daemon=True).start()
    threading.Thread(target=vigilar_salud, daemon=True).start()
    log("INFO", "panel arrancado en :8081", umbrales={"errores_pct": U_ERRORES, "p99_ms": U_P99})
    ThreadingHTTPServer(("0.0.0.0", 8081), Web).serve_forever()
