"""Panel P04 de solo lectura. El navegador nunca recibe credenciales de los servidores."""
import hashlib
import hmac
import http.client
import json
import math
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("P04_STATE", "/publish/ledger.json"))
SECRET = ROOT / "access.sha256"
INTERVAL = 5
ROUTES = {"EVO", "Respaldo", "Transición", "Sin servicio"}
PHASES = {"PASSIVE", "START", "ACTIVE", "DRAIN", "RETURN", "CONFLICT", "UNKNOWN"}
COUNTERS = ("peticiones","errores_5xx","en_curso","p50_ms","p99_ms","segundos_activo","eventos_pendientes")
PATHS = ("/salud/listo","/salud/vivo","/info","/metricas")
DEPS = ("identidad","hacienda","notificaciones")
COOKIE = "__Secure-P04"
SIGNER = secrets.token_bytes(32)
URL = "https://banco-evo.tailc3d68f.ts.net"
LAST = None
HISTORY = []
LOCK = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")


def state():
    try:
        if abs(time.time()-DATA.stat().st_mtime) > 16:
            raise ValueError()
        data=json.loads(DATA.read_bytes())
        route,phase=data["route"],data["phase"]
        if route in ROUTES and phase in PHASES:
            return route,phase,data["ledger"]
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return "Sin servicio","UNKNOWN",{"source":"unavailable","reason":"No se pudo verificar el estado del libro.",
        "captured_at":None,"recent":[],"by_type":[]}


def probe(path):
    t=time.monotonic()
    c=http.client.HTTPConnection("127.0.0.1",18082,timeout=3.0)
    try:
        c.request("GET",path,headers={"Accept":"application/json"})
        r=c.getresponse()
        value=json.loads(r.read(16384)) if r.status==200 else {}
        return r.status,round((time.monotonic()-t)*1000),value if isinstance(value,dict) else {}
    except (OSError,ValueError,http.client.HTTPException):
        return None,None,{}
    finally:
        c.close()


def public_reading(results):
    (code,latency,body),alive,info,metrics=results
    circuits=body.get("dependencias",{})
    version=info[2].get("version")
    record=metrics[2]
    counters={k:record[k] for k in COUNTERS if type(record.get(k)) in (int,float)
              and 0<=record[k]<=2**53 and math.isfinite(record[k])}
    safe={k:circuits[k] for k in DEPS if isinstance(circuits,dict)
          and circuits.get(k) in ("cerrado","abierto","semiabierto")}
    return dict(url=URL,checked_at=now(),code=code,latency_ms=latency,
        ok=(code==200 and body.get("estado")=="listo" and len(safe)==len(DEPS)),
        vivo_code=alive[0] if alive[0]!=200 or alive[2].get("estado")=="vivo" else None,
        info_code=info[0] if info[0]!=200 or info[2].get("servicio")=="banco" else None,
        metrics_code=metrics[0] if metrics[0]!=200 or len(counters)==len(COUNTERS) else None,
        version=version if isinstance(version,str) and re.fullmatch(r"v?\d+(\.\d+){0,3}",version) else None,
        metrics=counters,circuits=safe)


def sample():
    global LAST
    before=state()[:2]
    with ThreadPoolExecutor(max_workers=4) as pool:
        public=public_reading(list(pool.map(probe,PATHS)))
    route,phase,_=state()
    if (route,phase)!=before:
        route="Transición"
    if not public["ok"] and route in ("EVO","Respaldo"):
        route="Sin servicio"
    item={k:public[k] for k in ("checked_at","code","latency_ms","ok")}
    item.update(route=route,phase=phase)
    with LOCK:
        HISTORY.append(item)
        del HISTORY[:-180]
        LAST=dict(mode="live",interval_s=INTERVAL,route=route,phase=phase,public=public,
                  updated_at=public["checked_at"],history=list(HISTORY))


def sample_loop():
    deadline=threading.Event()
    while True:
        t=time.monotonic()
        try:
            sample()
        except Exception:
            print("No se pudo completar una comprobación",flush=True)
        deadline.wait(max(0.5,INTERVAL-time.monotonic()+t))


def view(private=False):
    with LOCK:
        if LAST is None:
            return None
        result=dict(LAST)
    if private:
        result["ledger"]=state()[2]
    return result


def signature(expiry):
    return hmac.digest(SIGNER,expiry.encode("ascii"),"sha256").hex()


def authorized(raw):
    try:
        c=SimpleCookie(raw)
        exp,sig=c[COOKIE].value.split(".")
        return time.time()<int(exp) and hmac.compare_digest(sig,signature(exp))
    except (Exception,):
        return False


def check_key(value):
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]{43}",value)) and hmac.compare_digest(
        hashlib.sha256(value.encode("ascii")).hexdigest(),SECRET.read_text().strip())


class Dashboard(BaseHTTPRequestHandler):
    def log_message(self,*_):
        pass

    def send(self,status,data=b"",mime="text/plain; charset=utf-8",headers=None):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","private, no-store, max-age=0")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        for k,v in (headers or {}).items():
            self.send_header(k,v)
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(data)

    def route(self):
        path=urlsplit(self.path).path
        if path=="/panel":
            return "/"
        return path[6:] if path.startswith("/panel/") else path

    def do_GET(self):
        path=self.route()
        private=path in ("/privado","/privado/","/privado/api/status")
        if private and not authorized(self.headers.get("Cookie","")):
            return self.send(401,b"Abre el acceso privado de los ponentes.")
        if path in ("/","/index.html","/privado","/privado/"):
            return self.send(200,(ROOT/("private.html" if private else "index.html")).read_bytes(),
                             "text/html; charset=utf-8")
        if path in ("/api/status","/privado/api/status"):
            obj=view(private)
            if not obj:
                return self.send(503,b"Primera comprobacion en curso.")
            return self.send(200,json.dumps(obj,allow_nan=False).encode(),"application/json")
        return self.send(404)

    do_HEAD=do_GET

    def do_POST(self):
        if self.route()!="/entrada":
            return self.send(404)
        if self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send(415)
        try:
            size=int(self.headers["Content-Length"])
            if not 0<size<=128:
                return self.send(413)
            value=parse_qs(self.rfile.read(size).decode("ascii"),max_num_fields=1)["access"][0]
            accepted=check_key(value)
        except (KeyError,TypeError,ValueError,OSError):
            accepted=False
        if not accepted:
            return self.send(403,b"Acceso no valido.")
        exp=str(int(time.time()+21600))
        return self.send(303,headers={"Location":"/panel/privado/",
            "Set-Cookie":f"{COOKIE}={exp}.{signature(exp)}; Path=/panel/; Max-Age=21600; Secure; HttpOnly; SameSite=Lax"})


if __name__=="__main__":
    server=ThreadingHTTPServer(("127.0.0.1",18093),Dashboard)
    threading.Thread(target=sample_loop,daemon=True).start()
    server.serve_forever()
