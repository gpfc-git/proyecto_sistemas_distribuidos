import time

import httpx

from app import config
from app.comun import cliente


def test_con_un_401_se_pide_otro_token(monkeypatch):
    monkeypatch.setattr(config, "url_de", lambda servicio: "http://pagos")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(
        401, json={"error": "token_caducado"}, request=httpx.Request("GET", "http://pagos/v1/pagos/x")))
    cliente._token.update(valor="token-viejo", hasta=time.time() + 900)
    cliente.llamar("pagos", "GET", "/v1/pagos/x")
    assert cliente._token["valor"] is None


def test_con_un_200_se_mantiene_el_token(monkeypatch):
    monkeypatch.setattr(config, "url_de", lambda servicio: "http://pagos")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(
        200, json={}, request=httpx.Request("GET", "http://pagos/v1/pagos/x")))
    cliente._token.update(valor="token-bueno", hasta=time.time() + 900)
    cliente.llamar("pagos", "GET", "/v1/pagos/x")
    assert cliente._token["valor"] == "token-bueno"
