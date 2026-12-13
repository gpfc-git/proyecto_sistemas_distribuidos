"""E10 · GET /v1/polizas/{id}/cobertura: correcta, protegida y en menos de 300 ms."""
import time
import uuid
from types import SimpleNamespace

from tests.conftest import cab
from tests.e10_comun import POLIZAS as polizas, entorno_e10  # noqa: F401

from app.comun.db import transaccion

HOSPITAL = cab("servicio-hospital", "servicio")


def crear(cli, plan):
    h = cab("servicio-aseguradora", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})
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
    assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=pizza", headers=HOSPITAL).status_code == 400  # acto inventado


def test_no_se_guarda_el_no_existe(cli):
    """Una póliza creada en la otra réplica tiene que verse al momento, aunque antes se preguntara por ella."""
    polizas._cache.clear()
    pid = "pol-" + uuid.uuid4().hex[:12]
    url = f"/v1/polizas/{pid}/cobertura?acto=ingreso"
    assert cli.get(url, headers=HOSPITAL).status_code == 404            # aún no existe
    with transaccion() as c:                                            # la «otra réplica» la crea
        c.execute("INSERT INTO polizas (id, titular, plan, iban) VALUES (?,?,?,?)",
                  (pid, "Sintético", "basico", "ES00"))
    assert cli.get(url, headers=HOSPITAL).status_code == 200            # se ve al momento


def test_cache_caduca(cli, monkeypatch):
    """Dentro del TTL se usa la caché; pasado el TTL se vuelve a leer la base de datos."""
    reloj = [1000.0]
    monkeypatch.setattr(polizas, "time", SimpleNamespace(monotonic=lambda: reloj[0]))
    polizas._cache.clear()
    pid = crear(cli, "basico")
    url = f"/v1/polizas/{pid}/cobertura?acto=urgencia"
    assert cli.get(url, headers=HOSPITAL).json()["cubierto"] is False   # basico: se guarda en caché
    with transaccion() as c:
        c.execute("UPDATE polizas SET plan='completo' WHERE id=?", (pid,))
    reloj[0] += polizas.TTL_CACHE - 1
    assert cli.get(url, headers=HOSPITAL).json()["cubierto"] is False   # aún vale la caché
    reloj[0] += 2
    assert cli.get(url, headers=HOSPITAL).json()["cubierto"] is True    # caducó: lee el plan nuevo


def test_menos_de_300_ms(cli, monkeypatch):
    monkeypatch.setenv("HOSPITAL_SUB", "servicio-hospital,servicio-latencia")   # otro sub del Hospital
    pid = crear(cli, "completo")
    h = cab("servicio-latencia", "servicio")
    tiempos = []
    for _ in range(20):
        t0 = time.perf_counter()
        assert cli.get(f"/v1/polizas/{pid}/cobertura?acto=ingreso", headers=h).status_code == 200
        tiempos.append((time.perf_counter() - t0) * 1000)
    assert max(tiempos) < 300, f"la más lenta tardó {max(tiempos):.0f} ms"