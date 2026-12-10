"""E10 · GET /v1/polizas/{id}/cobertura: correcta, protegida y en menos de 300 ms."""
import time
import uuid

from tests.conftest import cab
from tests.e10_comun import POLIZAS as polizas

HOSPITAL = cab("servicio-hospital", "servicio")


def crear(cli, plan):
    h = cab("servicio-e10", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})
    r = cli.post("/v1/polizas", json={"titular": "Sintético", "plan": plan, "iban": "ES00"}, headers=h)
    return r.json()["poliza"]


def test_cubierto_con_copago(cli):
    pid = crear(cli, "basico")
    r = cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso", headers=HOSPITAL)
    assert r.status_code == 200
    assert r.json()["cubierto"] is True and r.json()["copago_cent"] == 3000


def test_no_cubierto(cli):
    pid = crear(cli, "basico")
    r = cli.get(f"/v1/polizas/{pid}/cobertura?acto=urgencia", headers=HOSPITAL)
    assert r.json() == {"poliza": pid, "acto": "urgencia", "cubierto": False, "copago_cent": 0}


def test_errores(cli):
    assert cli.get("/v1/polizas/no-existe/cobertura?acto=ingreso", headers=HOSPITAL).status_code == 404
    pid = crear(cli, "basico")
    assert cli.get(f"/v1/polizas/{pid}/cobertura", headers=HOSPITAL).status_code == 400      # sin acto
    assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso").status_code == 401           # sin token
    assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso", headers=cab("ana")).status_code == 403


def test_no_se_guarda_el_no_existe(cli):
    """Una póliza recién creada en la otra réplica tiene que verse al momento."""
    polizas._cache.clear()
    pid = crear(cli, "completo")
    assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso", headers=HOSPITAL).status_code == 200


def test_menos_de_300_ms(cli):
    pid = crear(cli, "completo")
    h = cab("servicio-latencia", "servicio")
    tiempos = []
    for _ in range(20):
        t0 = time.perf_counter()
        assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso", headers=h).status_code == 200
        tiempos.append((time.perf_counter() - t0) * 1000)
    assert max(tiempos) < 300, f"la más lenta tardó {max(tiempos):.0f} ms"