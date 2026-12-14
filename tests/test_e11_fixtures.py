"""Arnés local del P08 con la aplicación común y dependencias simuladas."""
import importlib
import importlib.util
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import app as paquete_app
from app import config
from app.comun import auth, cliente, db, eventos, proteccion, registro

CARPETA = Path(__file__).resolve().parents[1] / "app" / "src" / "11-Centro-de-emergencias-112"
aislar_sondeo = importlib.import_module(
    f"app.src.{CARPETA.name}.pruebas.e11_sondeo",
).aislar_sondeo


@pytest.fixture(scope="session")
def p08():
    # Registramos el paquete por ruta igual que el cargador, con un nombre aislado para pytest.
    nombre = "equipo_p08_pruebas"
    spec = importlib.util.spec_from_file_location(
        nombre, CARPETA / "__init__.py", submodule_search_locations=[str(CARPETA)],
    )
    paquete = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = paquete
    spec.loader.exec_module(paquete)
    return importlib.import_module(f"{nombre}.dominio")


@pytest.fixture(scope="session")
def aplicacion(p08):
    # Carga una instancia propia de app/main.py sin tocar el módulo usado por las pruebas comunes.
    ruta = Path(paquete_app.__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("app_p08_pruebas", ruta)
    modulo = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as entorno:
        entorno.setattr(paquete_app, "dominio", p08, raising=False)
        entorno.setattr(registro, "configurar", lambda: None)
        spec.loader.exec_module(modulo)
    return modulo.app


@pytest.fixture(scope="module")
def sondeo_aislado():
    with aislar_sondeo():
        yield


@pytest.fixture
def monkeypatch(sondeo_aislado):
    # Cada prueba restaura sus mocks antes de que el módulo libere al outbox.
    with pytest.MonkeyPatch.context() as parche:
        yield parche


@pytest.fixture(autouse=True)
def red_bloqueada(monkeypatch):
    def prohibida(*_, **__):
        pytest.fail("Una prueba del P08 intentó acceder a la red")

    for metodo in ("request", "get", "post"):
        monkeypatch.setattr(httpx, metodo, prohibida)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", prohibida)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", prohibida)
    monkeypatch.setattr(cliente, "llamar", prohibida)
    monkeypatch.setattr(eventos, "arrancar_envio", lambda: None)


@pytest.fixture
def base(tmp_path, monkeypatch, p08):
    ruta = tmp_path / "p08.db"
    monkeypatch.setattr(config, "DB_RUTA", str(ruta))
    db.crear_esquema(p08.ESQUEMA)
    return ruta


@pytest.fixture(scope="session")
def clave_rsa():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def cab(clave_rsa, monkeypatch, p08):
    autenticacion = importlib.import_module(f"{p08.__package__}.autenticacion")
    for verificador in (auth, autenticacion):
        monkeypatch.setattr(verificador, "_cache", {
            "claves": {"p08-prueba": clave_rsa.public_key()}, "hasta": time.time() + 3600,
        })

    def autorizar(sub="dueno-prueba", rol="ciudadano", *, clave=None, expira_en=300):
        token = jwt.encode(
            {"sub": sub, "rol": rol, "exp": int(time.time()) + expira_en},
            clave_rsa, algorithm="RS256", headers={"kid": "p08-prueba"},
        )
        headers = {"Authorization": f"Bearer {token}"}
        if clave is not None:
            headers["Idempotency-Key"] = clave
        return headers

    return autorizar


@pytest.fixture
def cli(aplicacion, base, cab, monkeypatch):
    monkeypatch.setattr(proteccion, "CUBETA", proteccion.Cubeta(100))
    with TestClient(aplicacion, raise_server_exceptions=False) as cliente_local:
        yield cliente_local


@pytest.fixture
def reloj(p08, monkeypatch):
    reloj_local = SimpleNamespace(ahora=1000.0)

    def leer():
        return reloj_local.ahora

    monkeypatch.setattr(p08.cola, "time", leer)
    monkeypatch.setattr(p08.repositorio, "time", SimpleNamespace(time=leer))
    return reloj_local


@pytest.fixture
def nuevo(p08, base):
    def crear(gravedad):
        datos = p08.NuevoIncidente(ubicacion="Sector ficticio", gravedad=gravedad, descripcion="Simulación")
        with db.transaccion() as c:
            return p08.repositorio.crear_incidente(c, "dueno-prueba", datos).id

    return crear
