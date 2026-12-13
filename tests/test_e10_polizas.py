"""E10 · POST /v1/polizas, planes y obtener(). Hitos S3/S4/S7 (contrato) y S2/S7 (idempotencia)."""
import uuid

import pytest

from app.comun.db import lectura
from tests.conftest import cab
from tests.e10_comun import POLIZAS as polizas, entorno_e10  # noqa: F401

CUERPO = {"titular": "Titular Sintético", "plan": "basico", "iban": "ES0000000000000000000001"}


def servicio(sub="servicio-aseguradora", **extra):      # solo la propia Aseguradora crea pólizas
    return cab(sub, "servicio", **{"Idempotency-Key": uuid.uuid4().hex, **extra})


def test_planes_y_copago():
    assert polizas.copago("basico", "ingreso") == 3000
    assert polizas.copago("completo", "ingreso") == 0          # cubierto, sin copago
    assert not polizas.cubre("basico", "urgencia")
    with pytest.raises(ValueError):
        polizas.copago("basico", "urgencia")                   # no cubierto ≠ copago 0
    with pytest.raises(ValueError):
        polizas.copago("inventado", "ingreso")


def test_crear_poliza_201_y_obtener(cli):
    r = cli.post("/v1/polizas", json=CUERPO, headers=servicio())
    assert r.status_code == 201
    pid = r.json()["poliza"]
    with lectura() as c:
        p = polizas.obtener(c, pid)
        assert p["plan"] == "basico" and p["titular"] == CUERPO["titular"]
        assert polizas.obtener(c, "no-existe") is None


def test_idempotencia(cli):
    h = servicio("servicio-aseguradora")
    r1 = cli.post("/v1/polizas", json=CUERPO, headers=h)
    r2 = cli.post("/v1/polizas", json=CUERPO, headers=h)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["poliza"] == r2.json()["poliza"]           # no crea otra
    assert r2.headers.get("Idempotent-Replayed") == "true"
    otro = cli.post("/v1/polizas", json={**CUERPO, "titular": "Otro"}, headers=h)
    assert otro.status_code == 409                              # misma clave, otro cuerpo
    sin_clave = cab("servicio-aseguradora", "servicio")
    assert cli.post("/v1/polizas", json=CUERPO, headers=sin_clave).status_code == 400


def test_solo_rol_servicio(cli):
    assert cli.post("/v1/polizas", json=CUERPO).status_code == 401
    h = cab("ana", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex})
    assert cli.post("/v1/polizas", json=CUERPO, headers=h).status_code == 403


@pytest.mark.parametrize("cuerpo", [
    {"plan": "basico", "iban": "ES00"},                        # falta titular
    {**CUERPO, "titular": ""},                                 # vacío
    {**CUERPO, "titular": "x" * 201},                          # demasiado largo
    {**CUERPO, "extra": 1},                                    # campo no previsto
    {**CUERPO, "plan": "inventado"},                           # plan que no existe
])
def test_validacion_400(cli, cuerpo):
    assert cli.post("/v1/polizas", json=cuerpo, headers=servicio("servicio-aseguradora")).status_code == 400