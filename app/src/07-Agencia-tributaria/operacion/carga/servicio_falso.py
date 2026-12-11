"""Pagos y Notificaciones FALSOS, solo para la prueba de carga: así no cargamos los servicios de otros grupos
(regla 1 de las reglas de juego). Responde a todo:
  POST /v1/pagos   → 201 {"id", "estado": "completado"}  (misma Idempotency-Key → mismo id)
  POST /v1/eventos → 200 {"estado": "procesado"}
  GET  /salud/*    → 200
RETARDO_MS simula un Pagos lento (p. ej. 300)."""
import json
import os
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RETARDO = float(os.environ.get("RETARDO_MS", "0")) / 1000
vistos = {}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def responder(self, codigo, cuerpo):
        datos = json.dumps(cuerpo).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        self.responder(200, {"estado": "vivo"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        time.sleep(RETARDO)
        if self.path.startswith("/v1/pagos"):
            clave = self.headers.get("idempotency-key") or uuid.uuid4().hex
            pid = vistos.setdefault(clave, uuid.uuid4().hex[:12])
            self.responder(201, {"id": pid, "estado": "completado"})
        else:
            self.responder(200, {"estado": "procesado"})

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 9100), H).serve_forever()
