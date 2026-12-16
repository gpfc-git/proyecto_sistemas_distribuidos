"""E03 · G5: la configuración de despliegue (S11) es coherente. RESPONSABLE: Gonzalo.

Solo lee ficheros, menos la prueba de nginx.conf, que necesita Docker (el CI lo tiene) y sin él se salta.
"""
import importlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml   # llega con uvicorn[standard] (requirements.txt)

RAIZ = Path(__file__).resolve().parents[2]
CARPETA = RAIZ / "app/src/03-Pasarela-de-pagos"
dominio = importlib.import_module("app.src.03-Pasarela-de-pagos.core.dominio")


def variables() -> dict:
    """Las líneas activas (no comentadas) de env.example."""
    lineas = (CARPETA / "env.example").read_text(encoding="utf-8").splitlines()
    return dict(l.split("=", 1) for l in lineas if l.strip() and not l.startswith("#"))


def api() -> dict:
    return yaml.safe_load((CARPETA / "compose.pagos.yaml").read_text(encoding="utf-8"))["services"]["api"]


def test_compose_file_apunta_a_ficheros_que_existen():
    """`docker compose up` sin -f: COMPOSE_FILE debe nombrar ficheros reales, desde la raíz."""
    env = variables()
    ficheros = env["COMPOSE_FILE"].split(env["COMPOSE_PATH_SEPARATOR"])
    assert ficheros[0] == "compose.yaml" and len(ficheros) == 2
    for f in ficheros:
        assert (RAIZ / f).is_file(), f


def test_env_example_no_pisa_ciudad_json():
    """Una IDENTIDAD_URL o URL_* activa, aunque esté vacía, gana a ciudad.json en la máquina."""
    activas = set(variables())
    assert not {k for k in activas if k == "IDENTIDAD_URL" or k.startswith("URL_")}, activas


def test_compose_arranca_nuestro_modulo():
    """El módulo que carga uvicorn existe (un typo aquí deja las réplicas reiniciándose sin fin)."""
    modulo = next(a for a in api()["command"] if a.endswith(":app")).split(":")[0]
    assert modulo == "app.src.03-Pasarela-de-pagos.arranque"
    assert (RAIZ / (modulo.replace(".", "/") + ".py")).is_file()


def test_ciudad_json_montado_donde_lo_lee_config():
    """CIUDAD_JSON apunta al ciudad.json montado, y este es JSON válido con todas nuestras dependencias."""
    servicio = api()
    assert f"./ciudad.json:{servicio['environment']['CIUDAD_JSON']}:ro" in servicio["volumes"]
    ciudad = json.loads((RAIZ / "ciudad.json").read_text(encoding="utf-8"))
    assert set(dominio.DEPENDENCIAS) <= set(ciudad), set(dominio.DEPENDENCIAS) - set(ciudad)
    # Una URL de plantilla («http://<IP_BANCO>») deja todos los pagos en pendiente sin ningún error.
    assert all(ciudad[d].startswith("http") and "<" not in ciudad[d] for d in dominio.DEPENDENCIAS), ciudad


def test_lb_monta_nuestro_nginx():
    """Si el fichero no existe, Docker crea una carpeta con ese nombre y nginx no arranca."""
    compose = yaml.safe_load((CARPETA / "compose.pagos.yaml").read_text(encoding="utf-8"))
    [montado] = [v for v in compose["services"]["lb"]["volumes"] if ":/etc/nginx/nginx.conf" in v]
    assert (RAIZ / montado.split(":")[0]).is_file()


def test_nginx_acepta_nuestro_fichero():
    """Un error en nginx.conf no deja arrancar lb: el servicio entero caído. Con la misma imagen que compose.yaml."""
    try:
        subprocess.run(["docker", "info"], check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pytest.skip("sin Docker")
    imagen = yaml.safe_load((RAIZ / "compose.yaml").read_text(encoding="utf-8"))["services"]["lb"]["image"]
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{CARPETA / 'nginx.conf'}:/etc/nginx/nginx.conf:ro",
                        imagen, "nginx", "-t"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


def test_modo_carga_no_sale_hacia_otros_equipos():
    """Todas nuestras dependencias apuntan a un servicio del propio compose, o a ninguna parte."""
    carga = yaml.safe_load((CARPETA / "ops/compose.carga.yaml").read_text(encoding="utf-8"))
    env = carga["services"]["api"]["environment"]
    urls = {d: env["IDENTIDAD_URL" if d == "identidad" else f"URL_{d.upper()}"] for d in dominio.DEPENDENCIAS}
    assert set(urls.values()) <= {"http://identidad-falsa:9000", "http://banco-falso:9100", "http://nadie.invalid"}, urls
