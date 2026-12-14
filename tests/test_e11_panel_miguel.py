import time
from importlib import import_module

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dev import identidad_falsa
from tests.test_e11_fixtures import monkeypatch, red_bloqueada, sondeo_aislado  # noqa: F401

panel = import_module("app.src.11-Centro-de-emergencias-112.panel")
autenticacion = import_module("app.src.11-Centro-de-emergencias-112.autenticacion")


@pytest.fixture
def identidad(monkeypatch):
    cliente = TestClient(identidad_falsa.app)
    monkeypatch.setattr(autenticacion, "_cache", {"claves": {}, "hasta": 0})
    monkeypatch.setattr(autenticacion, "consultar_jwks", lambda: cliente.get("/.well-known/jwks.json"))
    return cliente


def token(identidad, usuario="inspector-sintetico"):
    respuesta = identidad.post("/v1/tokens", json={"usuario": usuario, "clave": "dev"})
    return respuesta.json()["token"]


def cliente_panel(proveedor):
    app = FastAPI()
    app.include_router(panel.crear_router_panel(proveedor))
    return TestClient(app)


@pytest.mark.parametrize(
    ("estadisticas", "esperado"),
    [
        (panel.EstadisticasPanel({}, 0, 0, 0, 0), ([0, 0, 0, 0, 0], None, 0, 0)),
        (panel.EstadisticasPanel({1: 2, 2: None, 3: 1, 5: 4}, 3, 2, 10, 4), ([2, 0, 1, 0, 4], 2.5, 3, 2)),
        (panel.EstadisticasPanel({5: 1}, 0, 0, 0, 1), ([0, 0, 0, 0, 1], 0, 0, 0)),
    ],
)
def test_panel(identidad, estadisticas, esperado):
    cliente = cliente_panel(lambda: estadisticas)
    respuesta = cliente.get("/v1/panel", headers={"Authorization": f"Bearer {token(identidad)}"})
    grupos, media, pendientes, criticos = esperado
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "abiertos_por_gravedad": dict(zip("12345", grupos)),
        "tiempo_medio_asignacion_segundos": media,
        "pendientes": pendientes,
        "criticos_pendientes": criticos,
    }


@pytest.mark.parametrize(
    ("caso", "codigo"),
    [("ausente", 401), ("malformado", 401), ("caduco", 401), ("firma", 401), ("ciudadano", 403), ("servicio", 403)],
)
def test_acceso_panel(identidad, caso, codigo):
    cliente = cliente_panel(lambda: pytest.fail("El acceso debe rechazarse antes de consultar los datos"))
    tokens = {
        "malformado": "token.invalido",
        "ciudadano": token(identidad, "ciudadano-sintetico"),
        "servicio": token(identidad, "servicio-emergencias-sintetico"),
        "caduco": jwt.encode(
            {"sub": "inspector", "rol": "inspector", "exp": int(time.time()) - 1},
            identidad_falsa.CLAVE, algorithm="RS256", headers={"kid": identidad_falsa.KID},
        ),
    }
    valido = token(identidad)
    cabecera, datos, firma = valido.split(".")
    primer_caracter = "A" if firma[0] != "A" else "B"
    tokens["firma"] = f"{cabecera}.{datos}.{primer_caracter}{firma[1:]}"
    headers = {} if caso == "ausente" else {"Authorization": f"Bearer {tokens[caso]}"}
    assert cliente.get("/v1/panel", headers=headers).status_code == codigo


def test_panel_jwks_durante_caida(identidad, monkeypatch):
    cliente = cliente_panel(lambda: panel.EstadisticasPanel({}, 0, 0, 0, 0))
    headers = {"Authorization": f"Bearer {token(identidad)}"}
    assert cliente.get("/v1/panel", headers=headers).status_code == 200
    intentos = []

    def caido():
        intentos.append("jwks")
        raise httpx.ConnectError("Identidad temporalmente caída")

    monkeypatch.setattr(autenticacion, "consultar_jwks", caido)
    assert cliente.get("/v1/panel", headers=headers).status_code == 200
    assert not intentos
    autenticacion._cache["hasta"] = 0
    assert cliente.get("/v1/panel", headers=headers).status_code == 200
    assert len(intentos) == 1
