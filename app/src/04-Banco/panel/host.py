"""Panel P04 de solo lectura. El navegador nunca recibe credenciales de los servidores."""

import http.client
import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("P04_STATE", "/publish/ledger.json"))
INTERVAL = 2
ROUTES = {"EVO", "Respaldo", "Transición", "Sin servicio"}
PHASES = {"PASSIVE", "START", "ACTIVE", "DRAIN", "RETURN", "CONFLICT", "UNKNOWN"}
COUNTERS = (
    "peticiones",
    "errores_5xx",
    "en_curso",
    "p50_ms",
    "p99_ms",
    "segundos_activo",
    "eventos_pendientes",
)
PATHS = ("/salud/listo", "/salud/vivo", "/info", "/metricas")
DEPS = ("identidad", "hacienda", "notificaciones")
URL = "https://banco-evo.tailc3d68f.ts.net"
LAST = None
HISTORY = []
LOCK = threading.Lock()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def state():
    try:
        if abs(time.time() - DATA.stat().st_mtime) > 16:
            raise ValueError()
        data = json.loads(DATA.read_bytes())
        route, phase = data["route"], data["phase"]
        if route in ROUTES and phase in PHASES:
            return route, phase, data["ledger"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return (
        "Sin servicio",
        "UNKNOWN",
        {
            "source": "unavailable",
            "reason": "No se pudo verificar el estado del libro.",
            "captured_at": None,
            "recent": [],
            "by_type": [],
        },
    )


def probe(path):
    t = time.monotonic()
    c = http.client.HTTPConnection("127.0.0.1", 18082, timeout=3.0)
    try:
        c.request(
            "GET",
            path,
            headers={"Accept": "application/json", "User-Agent": "P04-observador/1.0"},
        )
        r = c.getresponse()
        value = json.loads(r.read(16384)) if r.status == 200 else {}
        return (
            r.status,
            round((time.monotonic() - t) * 1000),
            value if isinstance(value, dict) else {},
        )
    except (OSError, ValueError, http.client.HTTPException):
        return None, None, {}
    finally:
        c.close()


def public_reading(results):
    (code, latency, body), alive, info, metrics = results
    circuits = body.get("dependencias", {})
    version = info[2].get("version")
    record = metrics[2]
    counters = {
        k: record[k]
        for k in COUNTERS
        if type(record.get(k)) in (int, float)
        and 0 <= record[k] <= 2**53
        and math.isfinite(record[k])
    }
    safe = {
        k: circuits[k]
        for k in DEPS
        if isinstance(circuits, dict)
        and circuits.get(k) in ("cerrado", "abierto", "semiabierto")
    }
    return {
        "url": URL,
        "checked_at": now(),
        "code": code,
        "latency_ms": latency,
        "ok": (
            code == 200 and body.get("estado") == "listo" and len(safe) == len(DEPS)
        ),
        "vivo_code": alive[0]
        if alive[0] != 200 or alive[2].get("estado") == "vivo"
        else None,
        "info_code": info[0]
        if info[0] != 200 or info[2].get("servicio") == "banco"
        else None,
        "metrics_code": metrics[0]
        if metrics[0] != 200 or len(counters) == len(COUNTERS)
        else None,
        "version": version
        if isinstance(version, str) and re.fullmatch(r"v?\d+(\.\d+){0,3}", version)
        else None,
        "metrics": counters,
        "circuits": safe,
    }


def sample():
    global LAST
    before = state()[:2]
    with ThreadPoolExecutor(max_workers=4) as pool:
        public = public_reading(list(pool.map(probe, PATHS)))
    route, phase, _ = state()
    if (route, phase) != before:
        route = "Transición"
    if not public["ok"] and route in ("EVO", "Respaldo"):
        route = "Sin servicio"
    item = {k: public[k] for k in ("checked_at", "code", "latency_ms", "ok")}
    item.update(route=route, phase=phase)
    with LOCK:
        HISTORY.append(item)
        del HISTORY[:-450]
        LAST = {
            "mode": "live",
            "interval_s": INTERVAL,
            "route": route,
            "phase": phase,
            "public": public,
            "updated_at": public["checked_at"],
            "history": list(HISTORY),
        }


def sample_loop():
    deadline = threading.Event()
    while True:
        t = time.monotonic()
        try:
            sample()
        except (OSError, RuntimeError, TypeError, ValueError, KeyError, http.client.HTTPException):
            print("No se pudo completar una comprobación", flush=True)
        deadline.wait(max(0.5, INTERVAL - time.monotonic() + t))


LEDGER_FIELDS = (
    "accounts",
    "balances_cents",
    "bridge_cents",
    "deposits_cents",
    "negative_accounts",
    "mismatched_accounts",
    "pending_events",
    "sent_events",
    "pending_notices",
    "movements",
)
OPERATIONS = ("deposito", "transferencia", "cargo", "abono")


def summary(data):
    unavailable = {
        "source": "unavailable",
        "reason": "No hay una lectura verificada del libro.",
        "captured_at": None,
        "recent": [],
        "by_type": [],
    }

    def stamp(value):
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        return value

    def integer(value):
        if type(value) is not int or abs(value) > 2**53 - 1:
            raise ValueError
        return value

    def item(entry, field):
        if entry["type"] not in OPERATIONS:
            raise ValueError
        return {
            "type": entry["type"],
            "cents": integer(entry["cents"]),
            field: stamp(entry[field]) if field == "time" else integer(entry[field]),
        }

    try:
        if data.get("source") != "live":
            return unavailable
        captured = datetime.strptime(data["captured_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=UTC
        )
        if not -2 <= time.time() - captured.timestamp() <= 10:
            return unavailable
        result = {key: integer(data[key]) for key in LEDGER_FIELDS}
        result.update(
            source=data["source"],
            captured_at=stamp(data["captured_at"]),
            balanced=result["balances_cents"] == result["deposits_cents"]
            and result["negative_accounts"] == result["mismatched_accounts"] == 0,
            recent=[item(x, "time") for x in data["recent"][:100]],
            by_type=[item(x, "count") for x in data["by_type"][:4]],
        )
        if sum(x["count"] for x in result["by_type"]) != result["movements"]:
            return unavailable
        return result
    except (AttributeError, KeyError, ValueError, TypeError):
        return unavailable


def traffic(data, route):
    categories = ("panel", "health", "info", "reads", "writes", "other")
    try:
        if route not in ("EVO", "Respaldo") or data["server"] != route:
            return None
        start, end = [
            datetime.strptime(data[key], "%Y-%m-%dT%H:%M:%SZ")
            .replace(tzinfo=UTC)
            .timestamp()
            for key in ("from", "until")
        ]
        if end - start != 60 or not -2 <= time.time() - end <= 12:
            return None
        counts = {k: data[k] for k in (*categories, "limited", "errors", "total")}
        if any(type(n) is not int or not 0 <= n < 2**53 for n in counts.values()):
            return None
        if sum(counts[k] for k in categories) != counts["total"]:
            return None
        if counts["limited"] + counts["errors"] > counts["total"]:
            return None
        return {"server": route, "from": data["from"], "until": data["until"], **counts}
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def view():
    with LOCK:
        if LAST is None:
            return None
        result = dict(LAST)
    route, phase, data = state()
    result["ledger"] = summary({})
    result["traffic"] = None
    if not result["public"]["ok"] or (route, phase) != (
        result["route"],
        result["phase"],
    ):
        return result
    if route == "EVO" and phase == "PASSIVE":
        try:
            source = DATA.with_name("origen.json")
            if source.is_symlink() or source.stat().st_size > 32768:
                return result
            data = json.loads(source.read_bytes())
        except (OSError, ValueError, TypeError):
            return result
    elif route != "Respaldo" or phase not in ("ACTIVE", "CONFLICT"):
        return result
    result["ledger"] = summary(data)
    if route == "EVO" and isinstance(data, dict):
        result["traffic"] = traffic(data.get("traffic"), route)
    elif route == "Respaldo":
        try:
            source = DATA.with_name("traffic.json")
            if not source.is_symlink() and source.stat().st_size <= 1024:
                result["traffic"] = traffic(json.loads(source.read_bytes()), route)
        except (OSError, ValueError, TypeError):
            pass
    return result


class Dashboard(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, status, data=b"", mime="text/plain; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def route(self):
        path = urlsplit(self.path).path
        if path == "/panel":
            return "/"
        return path[6:] if path.startswith("/panel/") else path

    def do_GET(self):
        path = self.route()
        if path in ("/privado", "/privado/"):
            return self.send(303, headers={"Location": "/panel/"})
        if path in ("/", "/index.html"):
            return self.send(
                200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8"
            )
        if path == "/api/status":
            obj = view()
            if not obj:
                return self.send(503, b"Primera comprobacion en curso.")
            return self.send(
                200, json.dumps(obj, allow_nan=False).encode(), "application/json"
            )
        return self.send(404)

    do_HEAD = do_GET

    def do_POST(self):
        if self.route() == "/entrada":
            return self.send(303, headers={"Location": "/panel/"})
        return self.send(405)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 18093), Dashboard)
    threading.Thread(target=sample_loop, daemon=True).start()
    server.serve_forever()
