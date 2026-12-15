"""Sirve panel.html con los datos guardados de un minuto, para sacar la imagen del panel a posteriori (R4).

    python reconstruir.py panel.html 20261214-1457.json.gz 8757      # y abrir http://127.0.0.1:8757

Los datos salen de ~/panel_historial en la EC2 (ver «Lo que se guarda solo» en operacion/README.md).
"""
import gzip, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
pagina = open(sys.argv[1], "rb").read(); datos = gzip.open(sys.argv[2], "rb").read()
class Web(BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo, tipo = (datos, "application/json") if self.path.startswith("/datos") else (pagina, "text/html; charset=utf-8")
        self.send_response(200); self.send_header("Content-Type", tipo); self.end_headers(); self.wfile.write(cuerpo)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[3])), Web).serve_forever()
