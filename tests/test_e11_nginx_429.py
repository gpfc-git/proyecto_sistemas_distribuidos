"""Contrato del 429 emitido por nginx antes de llegar al servicio."""
import json
import re
from pathlib import Path


def test_limite_local_nginx_devuelve_json_y_retry_after():
    ruta = Path(__file__).resolve().parents[1] / "app/src/11-Centro-de-emergencias-112/nginx.p08.conf"
    config = ruta.read_text()
    assert "proxy_intercept_errors off;" in config
    assert "error_page 429 = @p08_limite;" in config
    bloque = config.split("location @p08_limite {", 1)[1].split("\n    }", 1)[0]
    assert "default_type application/json;" in bloque
    assert "add_header Retry-After 1 always;" in bloque
    assert "add_header X-Request-Id $request_id always;" in bloque
    cuerpo = re.search(r"return 429 '([^']+)';", bloque)
    assert cuerpo
    error = json.loads(cuerpo.group(1))
    assert error["error"] == "demasiadas_peticiones"
    assert error["detalle"]
